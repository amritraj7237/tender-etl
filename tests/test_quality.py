import csv

from tender_etl.load import link, load
from tender_etl.normalise import REASONS
from tender_etl.quality import write_report


def test_every_bad_row_is_in_the_csv_with_a_reason(db, fixtures, tmp_path):
    for source in ("assam", "himachal"):
        load(db, source, fixtures / f"{source}.jsonl")
    link(db)
    summary, rows_file = write_report(db, tmp_path)
    with rows_file.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == ["source", "raw_id", "severity", "reason", "meaning", "detail"]
    found = {(r["raw_id"], r["reason"]) for r in rows}
    assert {("2016_AP_1389_1", "value_zero"), ("2019_CD_14914_1", "value_missing"), ("2019_CFMS_12796_1", "test_tender"),
            ("2021_BoTC_20855_12", "closes_before_published"), ("2016_HPIPH_13836_1", "award_value_zero")} <= found
    assert len(rows) == db.query("SELECT count(*) AS n FROM issue")[0]["n"]
    assert all(r["meaning"] for r in rows)

    text = summary.read_text(encoding="utf-8")
    assert "| Assam | 21 | 19 | 2 |" in text
    assert "| Himachal Pradesh | 9 | 9 | 0 |" in text
    assert "`value_zero`" in text


def test_report_is_the_same_every_time(db, fixtures, tmp_path):
    load(db, "assam", fixtures / "assam.jsonl")
    link(db)
    first = [p.read_bytes() for p in write_report(db, tmp_path / "a")]
    assert first == [p.read_bytes() for p in write_report(db, tmp_path / "b")]


def test_all_reasons_are_explained():
    assert all(r.severity in ("rejected", "flagged", "repaired") and r.meaning for r in REASONS.values())
