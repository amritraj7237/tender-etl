import json

import pytest

from tender_etl import queries
from tender_etl.load import link, load


@pytest.fixture
def loaded(db, fixtures):
    for source in ("assam", "himachal"):
        load(db, source, fixtures / f"{source}.jsonl")
    link(db)
    return db


def ids(rows):
    return [r["tender_id"] for r in rows]


def test_closing_soon_is_ordered_and_bounded(loaded):
    # On 5 Jan 2017 both Bodoland lots and the first mammography notice close on 11 Jan.
    rows = queries.closing(loaded, "2017-01-05", days=14)
    assert ids(rows) == ["2016_HFWD_1323_2", "2016_BTCWR_1465_1", "2016_BTCWR_1465_2"]
    assert rows[0]["closing_at"] == "2017-01-11 12:00:00"
    assert rows[0]["days_left"] == 6
    assert ids(queries.closing(loaded, "2017-01-05", days=20)) == ids(rows) + ["2016_AP_1389_1"]


def test_closing_window_edges(loaded):
    # Closes 2017-01-11 12:00. Day 6 counts, day 5 does not reach it, and it is gone the day after.
    assert "2016_HFWD_1323_2" in ids(queries.closing(loaded, "2017-01-05", days=6))
    assert "2016_HFWD_1323_2" not in ids(queries.closing(loaded, "2017-01-05", days=5))
    assert "2016_HFWD_1323_2" in ids(queries.closing(loaded, "2017-01-11", days=0))
    assert "2016_HFWD_1323_2" not in ids(queries.closing(loaded, "2017-01-12", days=14))


def test_a_tender_not_published_yet_is_not_shown(loaded):
    assert "2016_HFWD_1323_7" not in ids(queries.closing(loaded, "2017-03-17", days=14))
    assert "2016_HFWD_1323_7" in ids(queries.closing(loaded, "2017-03-18", days=14))


def test_a_replaced_tender_disappears_only_once_its_replacement_is_out(loaded):
    # _6 and _7 both close on 27 March. _7 was published on 18 March and replaces _6.
    assert ids(queries.closing(loaded, "2017-03-17", days=14)) == ["2016_HFWD_1323_6"]
    assert ids(queries.closing(loaded, "2017-03-18", days=14)) == ["2016_HFWD_1323_7"]


def test_closing_can_be_limited_to_one_state(loaded):
    assert queries.closing(loaded, "2016-12-10", days=14, state="Assam") == []
    assert ids(queries.closing(loaded, "2016-12-10", days=14, state="Himachal Pradesh")) == ["2016_HPIPH_13836_1"]


def test_history_shows_the_whole_chain_from_any_member(loaded):
    chain = ["2016_HFWD_1323_2", "2016_HFWD_1323_3", "2016_HFWD_1323_6", "2016_HFWD_1323_7"]
    for tender_id in chain:
        assert ids(queries.history(loaded, tender_id)) == chain
    assert ids(queries.history(loaded, "2016_BTCWR_1465_1")) == ["2016_BTCWR_1465_1"]
    assert queries.history(loaded, "nope") == []


def test_award_ratio_uses_the_median(db, fixtures, tmp_path):
    base = json.loads((fixtures / "himachal.jsonl").read_text(encoding="utf-8").splitlines()[5])
    rows = []
    for n, percent in enumerate((80, 100, 400, 120)):
        r = json.loads(json.dumps(base))
        r["ocid"], r["tender"]["id"] = f"o{n}", f"t{n}"
        r["tender"]["title"] = f"Work {n}"
        r["tender"]["value"]["amount"] = 100000
        r["awards"][0]["value"]["amount"] = percent * 1000
        rows.append(r)
    path = tmp_path / "x.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    load(db, "himachal", path)
    result, = queries.award_ratio(db, min_tenders=4)
    assert (result["department"], result["tenders"], result["median_percent"]) == ("PWD", 4, 110.0)
    assert result["above_150"] == 1
    assert queries.award_ratio(db, min_tenders=5) == []


def test_award_ratio_leaves_out_tenders_without_a_usable_value(loaded):
    rows = queries.award_ratio(loaded, min_tenders=1)
    assert {r["department"]: r["tenders"] for r in rows} == {"PWD": 5, "HP Irrigation and Public Health": 1}


def test_reissued_by_department(loaded):
    rows = queries.reissued(loaded, min_notices=2)
    top = {r["department"]: (r["notices"], r["replaced"]) for r in rows}
    assert top["Health and Family Welfare Department"] == (4, 3)
    assert top["Industries and Commerce Department"] == (2, 1)
    assert "PWD" not in top   # nothing re-issued there


def test_a_cancelled_live_notice_is_not_closing_soon(db, fixtures, tmp_path):
    lines = [json.loads(line) for line in (fixtures / "worldbank.jsonl").read_text(encoding="utf-8").splitlines()]
    cancelled = next(r for r in lines if r["id"] == "OP00486452") | {"notice_status": "Cancelled"}
    path = tmp_path / "w.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in [lines[0], cancelled]), encoding="utf-8")
    load(db, "worldbank", path)
    assert ids(queries.closing(db, "2026-12-31", days=14)) == ["OP00487842"]
