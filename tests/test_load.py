import gzip
import json
import sqlite3

import pytest

from tender_etl.db import ConnectError, connect
from tender_etl.load import link, load
from tender_etl.suppliers import supplier_key

COUNTS = "SELECT (SELECT count(*) FROM tender) AS t, (SELECT count(*) FROM award) AS a, (SELECT count(*) FROM buyer) AS b, " \
         "(SELECT count(*) FROM supplier) AS s, (SELECT count(*) FROM tender_version) AS v, (SELECT count(*) FROM issue) AS i"


def write(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


@pytest.fixture
def one(fixtures):
    return json.loads((fixtures / "assam.jsonl").read_text(encoding="utf-8").splitlines()[4])   # 2016_BTCWR_1465_1


def test_first_load_and_counts(db, fixtures):
    result = load(db, "assam", fixtures / "assam.jsonl")
    assert (result.read, result.new, result.changed, result.unchanged, result.rejected) == (21, 19, 0, 0, 2)
    result = load(db, "himachal", fixtures / "himachal.jsonl")
    assert (result.read, result.new, result.rejected) == (9, 9, 0)
    assert db.query("SELECT count(*) AS n FROM tender")[0]["n"] == 28


def test_second_run_changes_nothing(db, fixtures):
    for source in ("assam", "himachal"):
        load(db, source, fixtures / f"{source}.jsonl")
    link(db)
    before = db.query(COUNTS), db.query("SELECT * FROM tender ORDER BY ocid"), db.query("SELECT * FROM issue ORDER BY source, raw_id, reason")
    for source, rows in (("assam", 19), ("himachal", 9)):
        again = load(db, source, fixtures / f"{source}.jsonl")
        assert (again.new, again.changed, again.unchanged) == (0, 0, rows)
    link(db)
    after = db.query(COUNTS), db.query("SELECT * FROM tender ORDER BY ocid"), db.query("SELECT * FROM issue ORDER BY source, raw_id, reason")
    assert before == after


def test_reads_gzip(db, fixtures, tmp_path):
    path = tmp_path / "a.jsonl.gz"
    path.write_bytes(gzip.compress((fixtures / "assam.jsonl").read_bytes()))
    assert load(db, "assam", path).new == 19


def test_an_amended_tender_is_updated_and_the_old_version_is_kept(db, tmp_path, one):
    load(db, "assam", write(tmp_path / "v1.jsonl", [one]))
    amended = json.loads(json.dumps(one))
    amended["date"] = "2022-10-30"
    amended["tender"]["value"]["amount"] = 16000000
    amended["tender"]["bidOpening"]["date"] = "25-01-2017 15:00"
    result = load(db, "assam", write(tmp_path / "v2.jsonl", [amended]))
    assert (result.new, result.changed) == (0, 1)
    tender, = db.query("SELECT value_inr, closing_at FROM tender")
    assert tender == {"value_inr": 16000000, "closing_at": "2017-01-25 15:00:00"}
    versions = db.query("SELECT version_no, value_inr, closing_at FROM tender_version ORDER BY version_no")
    assert [(v["version_no"], v["value_inr"], v["closing_at"]) for v in versions] == [
        (1, 15245278, "2017-01-11 15:00:00"), (2, 16000000, "2017-01-25 15:00:00")]


def test_an_older_file_does_not_overwrite_a_newer_one(db, tmp_path, one):
    newer = json.loads(json.dumps(one))
    newer["date"] = "2022-10-30"
    newer["tender"]["value"]["amount"] = 16000000
    load(db, "assam", write(tmp_path / "new.jsonl", [newer]))
    result = load(db, "assam", write(tmp_path / "old.jsonl", [one]))
    assert (result.new, result.changed, result.stale) == (0, 0, 1)
    assert db.query("SELECT value_inr FROM tender") == [{"value_inr": 16000000}]


def test_same_id_twice_in_one_file_keeps_the_latest(db, tmp_path, one):
    newer = json.loads(json.dumps(one))
    newer["date"] = "2022-10-30"
    newer["tender"]["title"] = "New title"
    result = load(db, "assam", write(tmp_path / "x.jsonl", [newer, one]))
    assert (result.read, result.new, result.changed) == (2, 1, 1)
    assert db.query("SELECT title FROM tender") == [{"title": "New title"}]
    assert db.query("SELECT count(*) AS n FROM tender_version") == [{"n": 2}]


def test_issues_follow_the_row(db, tmp_path, one):
    one["tender"]["value"]["amount"] = 0
    load(db, "assam", write(tmp_path / "v1.jsonl", [one]))
    assert [i["reason"] for i in db.query("SELECT reason FROM issue")] == ["value_zero"]
    one["date"] = "2022-10-30"
    one["tender"]["value"]["amount"] = 15245278
    load(db, "assam", write(tmp_path / "v2.jsonl", [one]))
    assert db.query("SELECT reason FROM issue") == []


def test_a_broken_line_is_rejected_and_the_rest_still_loads(db, tmp_path, one):
    path = tmp_path / "x.jsonl"
    path.write_text('{"ocid": "cut off\n' + json.dumps(one) + "\n[1, 2]\n", encoding="utf-8")
    result = load(db, "assam", path)
    assert (result.read, result.new, result.rejected) == (3, 1, 2)
    issues = db.query("SELECT raw_id, reason, severity FROM issue ORDER BY raw_id")
    assert issues == [{"raw_id": f"line {n}", "reason": "not_json", "severity": "rejected"} for n in (1, 3)]


def test_a_crash_leaves_the_database_as_it_was(db, tmp_path, one, monkeypatch):
    load(db, "assam", write(tmp_path / "v1.jsonl", [one]))
    other = json.loads(json.dumps(one))
    other["ocid"], other["tender"]["id"] = "ocds-x", "x"
    monkeypatch.setattr("tender_etl.load.write_awards", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        load(db, "assam", write(tmp_path / "v2.jsonl", [other]))
    assert db.query("SELECT ocid FROM tender") == [{"ocid": one["ocid"]}]


def test_reissued_tenders_are_linked(db, fixtures):
    load(db, "assam", fixtures / "assam.jsonl")
    result = link(db)
    rows = db.query("SELECT tender_id, superseded_by FROM tender WHERE superseded_by IS NOT NULL ORDER BY tender_id")
    short = {r["tender_id"]: r["superseded_by"].removeprefix("ocds-kjhdrl-") for r in rows}
    assert short == {
        "2016_HFWD_1323_2": "2016_HFWD_1323_3",
        "2016_HFWD_1323_3": "2016_HFWD_1323_6",      # only in this order once the swapped date is repaired
        "2016_HFWD_1323_6": "2016_HFWD_1323_7",
        "2017_PNRD_1668_1": "2017_PNRD_1668_3",      # "ReTender ..." in the title
        "2020_ICD_19581_1": "2020_ICD_19581_2",
    }
    assert (result.linked, result.same_day_groups) == (5, 1)
    flagged = db.query("SELECT raw_id FROM issue WHERE reason = 'same_day_repeat' ORDER BY raw_id")
    assert [f["raw_id"] for f in flagged] == ["2016_DOT_1139_1", "2016_DOT_1139_2"]


def test_supplier_spelling_variants_share_one_row(db, fixtures, tmp_path):
    rows = [json.loads(l) for l in (fixtures / "himachal.jsonl").read_text(encoding="utf-8").splitlines()[5:7]]
    rows[0]["awards"][0]["suppliers"][0]["name"] = "M/s Example Builders"
    rows[1]["awards"][0]["suppliers"][0]["name"] = "M/S  EXAMPLE BUILDERS."
    load(db, "himachal", write(tmp_path / "x.jsonl", rows))
    assert db.query("SELECT count(*) AS n FROM supplier") == [{"n": 1}]
    assert db.query("SELECT count(*) AS n FROM award") == [{"n": 2}]


def test_two_versions_with_one_date_do_not_flip_on_every_run(db, tmp_path, one):
    other = json.loads(json.dumps(one))
    other["tender"]["title"] = "Corrected title"
    path = write(tmp_path / "x.jsonl", [one, other])
    load(db, "assam", path)
    again = load(db, "assam", path)
    assert (again.new, again.changed) == (0, 0)
    assert db.query("SELECT title FROM tender") == [{"title": "Corrected title"}]
    assert db.query("SELECT count(*) AS n FROM tender_version") == [{"n": 2}]


def test_seeing_the_same_content_later_moves_the_date_forward(db, tmp_path, one):
    middle, last = json.loads(json.dumps(one)), json.loads(json.dumps(one))
    middle["date"], middle["tender"]["title"] = "2022-10-15", "Draft title"
    last["date"] = "2022-10-30"
    load(db, "assam", write(tmp_path / "1.jsonl", [one]))
    load(db, "assam", write(tmp_path / "3.jsonl", [last]))
    assert load(db, "assam", write(tmp_path / "2.jsonl", [middle])).stale == 1
    assert db.query("SELECT title FROM tender") == [{"title": one["tender"]["title"]}]


def test_live_notices_load_next_to_the_other_sources(db, fixtures):
    load(db, "assam", fixtures / "assam.jsonl")
    result = load(db, "worldbank", fixtures / "worldbank.jsonl")
    assert (result.read, result.new, result.rejected) == (8, 5, 3)
    again = load(db, "worldbank", fixtures / "worldbank.jsonl")
    assert (again.new, again.changed, again.unchanged) == (0, 0, 5)


def test_an_extended_live_deadline_is_an_amendment(db, fixtures, tmp_path):
    first = json.loads((fixtures / "worldbank.jsonl").read_text(encoding="utf-8").splitlines()[0])
    load(db, "worldbank", write(tmp_path / "v1.jsonl", [first]))
    later = first | {"submission_deadline_date": "2027-01-22T00:00:00Z", "fetched_at": "2027-01-05T11:00:00+00:00"}
    result = load(db, "worldbank", write(tmp_path / "v2.jsonl", [later]))
    assert (result.new, result.changed) == (0, 1)
    assert [v["closing_at"] for v in db.query("SELECT closing_at FROM tender_version ORDER BY version_no")] == ["2027-01-08 14:00:00", "2027-01-22 14:00:00"]


def test_description_and_bidder_count_are_stored(db, tmp_path, one):
    one["tender"]["numberOfTenderers"], one["tender"]["description"] = 4, "Boulder pitching on the left bank"
    load(db, "assam", write(tmp_path / "x.jsonl", [one]))
    assert db.query("SELECT bidder_count, description FROM tender") == [{"bidder_count": 4, "description": "Boulder pitching on the left bank"}]


@pytest.mark.parametrize("a, b, same", [
    ("NEW INDIA CONTRACTORS AND DEVELOPERS PRIVATE LIMITED", "New India Contractors & Developers Pvt. Ltd", True),
    ("Dogra Construction Co Pvt Ltd", "DOGRA CONSTRUCTION COMPANY PVT LTD", True),
    ("M/S INDU FURNITURE HOUSE", "Indu Furniture House", True),
    ("M/s Gopal Singh", "Gopal Singh", False),           # a firm and a person, no proof they are one
    ("Ajay Kumar Govt. Contractor", "Ajay Kumar", False),
    ("M.S. Associates", "S. Associates", False),         # initials, not "M/s"
])
def test_supplier_names_are_merged_only_when_it_is_a_spelling_difference(a, b, same):
    assert (supplier_key(a) == supplier_key(b)) is same


def test_a_database_from_an_older_version_is_a_clear_error(tmp_path):
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE tender (ocid TEXT PRIMARY KEY, title TEXT)")
    conn.commit()
    conn.close()
    with connect(path) as db, pytest.raises(ConnectError, match="older version"):
        db.create_schema()
