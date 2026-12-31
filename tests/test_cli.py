import json
import re
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from tender_etl.cli import main, rupees
from tender_etl.sources import SOURCES

ROOT = Path(__file__).parent.parent


@pytest.fixture
def project(tmp_path, fixtures, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.chdir(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    for source in ("assam", "himachal"):
        shutil.copy(fixtures / f"{source}.jsonl", data / f"{source}.jsonl")
    return tmp_path


@pytest.mark.parametrize("value, text", [(None, "not given"), (1000, "Rs 1,000"), (3073960, "Rs 30,73,960"), (20000000, "Rs 2,00,00,000"), (999, "Rs 999")])
def test_rupees(value, text):
    assert rupees(value) == text


def test_load_then_query(project, capsys):
    assert main(["load"]) == 0
    out = capsys.readouterr().out
    assert re.search(r"Assam +21 +19 +0 +0 +2", out)
    assert "5 tenders were re-issued" in out
    assert (project / "reports" / "data_quality.md").exists()

    assert main(["closing", "--as-of", "2017-01-05"]) == 0
    out = capsys.readouterr().out
    assert "3 tenders close between 2017-01-05 and 2017-01-19" in out
    assert "2016_BTCWR_1465_1" in out and "Rs 1,52,45,278" in out

    assert main(["history", "2016_HFWD_1323_7"]) == 0
    assert capsys.readouterr().out.count("2016_HFWD_1323_") == 4


def test_closing_says_why_it_is_empty(project, capsys):
    main(["load"])
    capsys.readouterr()
    assert main(["closing", "--as-of", "2026-12-30"]) == 0
    assert "The newest closing date in the database is 2021-04-28" in capsys.readouterr().out


def test_bad_input_is_a_clear_error(project, capsys):
    assert main(["closing", "--as-of", "30-12-2026"]) == 2
    assert "YYYY-MM-DD" in capsys.readouterr().err
    assert main(["closing", "--as-of", "2017-01-05"]) == 2
    assert "Run `python -m tender_etl load` first" in capsys.readouterr().err
    assert main(["history", "nope"]) == 2


def test_load_without_files_says_what_to_do(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.chdir(tmp_path)
    assert main(["load"]) == 2
    assert "python -m tender_etl fetch" in capsys.readouterr().err


def test_password_is_not_printed(project, capsys, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://someone:not-a-real-password@127.0.0.1:1/x?connect_timeout=2")
    assert main(["load"]) == 2
    shown = capsys.readouterr()
    assert "not-a-real-password" not in shown.out + shown.err
    assert "Could not connect" in shown.err


@pytest.fixture
def loaded(project, fixtures, capsys):
    shutil.copy(fixtures / "worldbank.jsonl", project / "data" / "worldbank.jsonl")
    assert main(["load"]) == 0
    return capsys.readouterr().out


def test_ingest_then_load_then_what_closes_soon(project, web, monkeypatch, capsys, fixtures):
    notices = [json.loads(line) for line in (fixtures / "worldbank.jsonl").read_text(encoding="utf-8").splitlines()]
    web.answer = lambda path: (200, {}, json.dumps({"total": "8", "procnotices": notices}).encode())
    monkeypatch.setitem(SOURCES, "worldbank", replace(SOURCES["worldbank"], url=web.url + "/notices"))
    assert main(["ingest", "--pages", "1"]) == 0
    out = capsys.readouterr().out
    assert "8 notices" in out and "data/worldbank.jsonl.gz" in out and "python -m tender_etl load" in out
    assert main(["load"]) == 0
    out = capsys.readouterr().out
    assert re.search(r"World Bank India +8 +5 +0 +0 +3", out) and re.search(r"Assam +21 +19", out)
    assert "reports/data_quality_live.md" in out
    assert main(["closing", "--as-of", "2026-12-31", "--state", "World Bank India"]) == 0
    out = capsys.readouterr().out
    assert "3 tenders close between 2026-12-31 and 2027-01-14" in out
    assert "00:00 means the notice gives no time" in out


def test_ingest_reports_a_server_error(project, web, monkeypatch, capsys):
    web.answer = lambda path: (404, {}, b"")
    monkeypatch.setitem(SOURCES, "worldbank", replace(SOURCES["worldbank"], url=web.url + "/notices"))
    assert main(["ingest"]) == 2
    assert "404" in capsys.readouterr().err
    assert main(["ingest", "--pages", "0"]) == 2


def test_fetch_leaves_the_live_source_alone(project, monkeypatch, capsys):
    asked = []
    monkeypatch.setattr("tender_etl.cli.fetch", lambda key, *a, **k: asked.append(key) or project / "data" / "assam.jsonl")
    assert main(["fetch"]) == 0
    assert asked == ["assam", "himachal"]


def test_search(loaded, capsys):
    assert main(["search", "bituminous OR irrigation"]) == 0
    out = capsys.readouterr().out
    assert re.search(r"\d+ tenders match", out) and "OP00487842" in out
    assert main(["search", "irrigation", "--open-on", "2026-12-31", "--limit", "1"]) == 0
    out = capsys.readouterr().out
    assert "2 tenders match" in out and "1 more, use --limit" in out
    assert main(["search", "bituminous", "--state", "World Bank India"]) == 0
    assert capsys.readouterr().out.startswith("1 tender matches\n")
    assert main(["search", "helicopter"]) == 0
    assert "0 tenders match" in capsys.readouterr().out
    assert main(["search", "irrigation", "--explain"]) == 0
    assert "tender_search" in capsys.readouterr().out


def test_search_minus_word_does_not_look_like_an_option(loaded, capsys):
    assert main(["search", "irrigation -minor"]) == 0
    assert "0 tenders match" in capsys.readouterr().out
    assert main(["search", "of the"]) == 2
    assert "at least one word" in capsys.readouterr().err


def test_bidders(loaded, capsys):
    assert main(["bidders", "--min", "1", "--all-names"]) == 0
    out = capsys.readouterr().out
    assert "Won twice or more" in out and "Supplier 1" in out and "Middle half" in out
    assert main(["bidders", "--min", "1"]) == 0
    assert "look like a person's name" in capsys.readouterr().out
    assert main(["bidders", "--department", "pwd", "--all-names"]) == 0
    assert "PWD" in capsys.readouterr().out
    assert main(["bidders", "--department", "Navy"]) == 2
    assert "PWD" in capsys.readouterr().err   # says which departments there are


def test_bidders_for_one_supplier(loaded, capsys):
    assert main(["bidders", "--supplier", "Supplier"]) == 0
    assert "suppliers match" in capsys.readouterr().out
    assert main(["bidders", "--supplier", "Supplier 1"]) == 0
    assert "Share %" in capsys.readouterr().out
    assert main(["bidders", "--supplier", "nobody at all"]) == 2


def test_closing_explains_an_empty_list_for_the_chosen_state(loaded, capsys):
    assert main(["closing", "--as-of", "2026-12-31", "--state", "Assam"]) == 0
    out = capsys.readouterr().out
    assert "0 tenders close" in out and "The newest closing date for Assam is 20" in out and "use --as-of with an earlier date" in out
    assert "2027" not in out.split("newest")[1]   # that is the live source, not Assam
    assert main(["closing", "--as-of", "2026-12-31", "--days", "0", "--state", "World Bank India"]) == 0
    out = capsys.readouterr().out
    assert "0 tenders close" in out and "earlier date" not in out   # some close later, so an earlier date is no help
