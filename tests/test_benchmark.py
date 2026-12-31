import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "benchmarks" / "search_speed.py"


def test_the_benchmark_runs(db, capsys, monkeypatch, fixtures):
    """Only that it works with today's query. A test is the wrong place to judge speed."""
    from tender_etl import search
    from tender_etl.load import load
    load(db, "assam", fixtures / "assam.jsonl")
    search.index(db)
    spec = importlib.util.spec_from_file_location("search_speed", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    script.run(db, copies=2)
    out = capsys.readouterr().out
    assert out.count("| `road` |") == (2 if db.postgres else 1)
    assert ("Execution Time" in out) == db.postgres
