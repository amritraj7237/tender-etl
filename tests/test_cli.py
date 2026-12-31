import re
import shutil
from pathlib import Path

import pytest

from tender_etl.cli import main, rupees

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
