"""The numbers in the README come from the real files, so these tests need `python -m tender_etl fetch` first."""
import shlex
import shutil
from pathlib import Path

import pytest

from tender_etl.cli import main

ROOT = Path(__file__).parent.parent
FILES = [ROOT / "data" / f"{key}.jsonl.gz" for key in ("assam", "himachal")]


@pytest.mark.skipif(not all(f.exists() for f in FILES), reason="run `python -m tender_etl fetch` to check the README numbers")
def test_readme_and_committed_report_show_the_real_output(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    for f in FILES:
        shutil.copy(f, tmp_path / "data" / f.name)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for command in ("load", "closing --as-of 2019-08-01 --limit 5", "history 2016_HFWD_1323_7", "award-ratio", "reissued --limit 5",
                    "bidders --limit 5", 'bidders --supplier "hydraulic engineering" --limit 3', 'search "solar light" --limit 5'):
        assert f"python -m tender_etl {command}" in readme
        assert main(shlex.split(command)) == 0
        assert capsys.readouterr().out.strip() in readme, f"README is out of date for: {command}"
    made = (tmp_path / "reports" / "data_quality.md").read_text(encoding="utf-8")
    assert made == (ROOT / "reports" / "data_quality.md").read_text(encoding="utf-8")
