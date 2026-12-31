import json

import pytest

from tender_etl.normalise import normalise, parse_amount


def row(fixtures, source, tender_id):
    for line in (fixtures / f"{source}.jsonl").read_text(encoding="utf-8").splitlines():
        data = json.loads(line)
        if data["tender"]["id"] == tender_id:
            return data
    raise KeyError(tender_id)


def reasons(issues):
    return {i.reason for i in issues}


@pytest.mark.parametrize("raw, value, reason", [
    (31061178, 31061178, None),
    ("30,73,960", 3073960, None),          # Indian digit grouping, stored as text in the source
    ("2,00,00,000", 20000000, None),
    (6048746.4, 6048746, None),
    (None, None, "value_missing"),
    ("NA", None, "value_missing"),
    (0, None, "value_zero"),
    ("0", None, "value_zero"),
    (2, None, "value_placeholder"),
    (999, None, "value_placeholder"),
    (1000, 1000, None),
    ("Rs. 5 lakh", None, "value_unreadable"),
    (-5000, None, "value_unreadable"),
])
def test_amounts(raw, value, reason):
    assert parse_amount(raw) == (value, reason)


def test_assam_row(fixtures):
    tender, issues = normalise("assam", row(fixtures, "assam", "2016_BTCWR_1465_1"))
    assert tender.ocid == "ocds-kjhdrl-2016_BTCWR_1465_1"
    assert tender.state == "Assam"
    assert tender.department == "Bodoland Territorial Council-WRD"
    assert tender.value_inr == 15245278
    assert tender.published_at == "2016-12-28 18:00:00"
    assert tender.closing_at == "2017-01-11 15:00:00"
    assert tender.closing_basis == "bid opening"   # this file has no closing date
    assert tender.stage == "Awarded"               # AOC = award of contract
    assert issues == []


def test_day_and_month_are_swapped_back_in_assam_published_dates(fixtures):
    # The source says 2017-06-03 but bids opened on 27-03-2017. It was really 6 March.
    tender, issues = normalise("assam", row(fixtures, "assam", "2016_HFWD_1323_6"))
    assert tender.published_at == "2017-03-06 18:50:00"
    assert reasons(issues) == {"published_date_swapped"}
    assert issues[0].severity == "repaired"
    assert "2017-06-03" in issues[0].detail


def test_date_with_day_over_12_is_left_alone(fixtures):
    tender, issues = normalise("assam", row(fixtures, "assam", "2016_HFWD_1323_7"))
    assert tender.published_at == "2017-03-18 17:20:00"
    assert issues == []


def test_same_day_and_month_needs_no_repair(fixtures):
    data = row(fixtures, "assam", "2016_BTCWR_1465_1")
    data["tender"]["datePublished"] = "2016-11-11 18:00:00"
    tender, issues = normalise("assam", data)
    assert tender.published_at == "2016-11-11 18:00:00"
    assert issues == []


def test_single_digit_hour(fixtures):
    data = row(fixtures, "assam", "2016_BTCWR_1465_1")
    data["tender"]["datePublished"] = "2016-12-28 9:05:00"
    assert normalise("assam", data)[0].published_at == "2016-12-28 09:05:00"


def test_himachal_row(fixtures):
    tender, issues = normalise("himachal", row(fixtures, "himachal", "2016_HPIPH_13836_1"))
    assert tender.state == "Himachal Pradesh"
    assert tender.department == "HP Irrigation and Public Health"
    assert tender.buyer_name.startswith("HP Irrigation and Public Health||Rekongpeo Circle")
    assert tender.published_at == "2016-12-06 17:00:00"
    assert tender.closing_at == "2016-12-21 16:00:00"
    assert tender.closing_basis == "closing date"
    assert tender.stage == "Awarded"
    first, second = tender.awards
    assert (first.award_no, first.amount_inr, first.award_date) == (1, 10062256, "2017-07-26")
    assert first.supplier == "Supplier 1"
    # The second award is Rs 0 to a supplier called "contractor". Neither is real.
    assert (second.amount_inr, second.supplier) == (None, None)
    assert reasons(issues) == {"award_value_zero", "supplier_placeholder"}


def test_himachal_dates_are_not_swapped(fixtures):
    data = row(fixtures, "himachal", "2015_PWD_10161_1")
    assert data["tender"]["datePublished"].startswith("2016-01-04")
    assert normalise("himachal", data)[0].published_at == "2016-01-04 10:00:00"


def test_missing_award_date_is_flagged(fixtures):
    tender, issues = normalise("himachal", row(fixtures, "himachal", "2017_PWD_14798_14"))
    assert tender.awards[0].award_date is None
    assert "award_date_missing" in reasons(issues)


@pytest.mark.parametrize("source, tender_id, reason", [
    ("assam", "2019_CD_14914_1", "value_missing"),
    ("assam", "2016_AP_1389_1", "value_zero"),
    ("assam", "2019_APGCL_14660_1", "value_placeholder"),
    ("himachal", "2020_DFHW_34934_1", "value_missing"),
    ("himachal", "2017_HO_16631_1", "value_zero"),
    ("himachal", "2019_DMEHP_32870_1", "value_placeholder"),
])
def test_bad_value_keeps_the_tender_but_blanks_the_value(fixtures, source, tender_id, reason):
    tender, issues = normalise(source, row(fixtures, source, tender_id))
    assert tender.value_inr is None
    issue = next(i for i in issues if i.reason == reason)
    assert issue.severity == "flagged"
    assert issue.raw_id == tender_id


def test_very_large_value_is_kept_and_flagged(fixtures):
    tender, issues = normalise("assam", row(fixtures, "assam", "2020_ICD_19581_1"))
    assert tender.value_inr == 20_000_000_000
    assert "value_very_large" in reasons(issues)


@pytest.mark.parametrize("tender_id, reason", [
    ("2021_BoTC_20855_12", "closes_before_published"),   # published 2022, opened 2021
    ("2019_CFMS_12796_1", "test_tender"),
])
def test_rejected_rows(fixtures, tender_id, reason):
    tender, issues = normalise("assam", row(fixtures, "assam", tender_id))
    assert tender is None
    assert [i.reason for i in issues if i.severity == "rejected"] == [reason]


@pytest.mark.parametrize("change, reason", [
    (lambda d: d["tender"].pop("id"), "id_missing"),
    (lambda d: d.pop("ocid"), "id_missing"),
    (lambda d: d["tender"].update(title="  "), "title_missing"),
    (lambda d: d["buyer"].update(name="NA"), "buyer_missing"),
    (lambda d: d.pop("buyer"), "buyer_missing"),
    (lambda d: d["tender"].pop("datePublished"), "published_date_unreadable"),
    (lambda d: d["tender"].update(datePublished="soon"), "published_date_unreadable"),
    (lambda d: d["tender"].update(bidOpening={}), "closing_date_unreadable"),
])
def test_rows_without_required_fields_are_rejected(fixtures, change, reason):
    data = row(fixtures, "assam", "2016_BTCWR_1465_1")
    change(data)
    tender, issues = normalise("assam", data, line_no=7)
    assert tender is None
    assert [i.reason for i in issues if i.severity == "rejected"] == [reason]
    assert issues[0].raw_id == ("line 7" if reason == "id_missing" else "2016_BTCWR_1465_1")


def test_a_real_tender_that_mentions_testing_is_not_a_test_tender(fixtures):
    data = row(fixtures, "assam", "2016_BTCWR_1465_1")
    data["tender"]["title"] = "Supply of soil test kits and testing tender documents"
    assert normalise("assam", data)[0] is not None


def test_spaces_in_text_are_collapsed(fixtures):
    data = row(fixtures, "assam", "2016_BTCWR_1465_1")
    data["tender"]["title"] = " Road   from A\nto B "
    assert normalise("assam", data)[0].title == "Road from A to B"
