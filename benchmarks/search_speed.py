"""How much faster is the text index than LIKE? Run `load` first, then:

  python benchmarks/search_speed.py                 the loaded tenders, SQLite or PostgreSQL (DATABASE_URL)
  python benchmarks/search_speed.py --copies 22     PostgreSQL only: also a table with every tender 22 times

Both ways run the same query with the same filters and order. Only the text condition differs.
"""
import argparse
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from tender_etl import search
from tender_etl.db import connect, read_sql

SEARCHES = {"solar light": ["solar", "light"], "bituminous concrete": ["bituminous", "concrete"], "ambulance": ["ambulance"], "road": ["road"]}
RUNS = 9


def like(words):
    return " AND ".join(f"lower(t.title || ' ' || COALESCE(t.description, '')) LIKE '%{w}%'" for w in words)


def measure(db, sql, params):
    times = []
    for _ in range(RUNS):
        start = time.perf_counter()
        rows = db.query(sql, params)
        times.append(1000 * (time.perf_counter() - start))
    return statistics.median(times), rows[0]["total"] if rows else 0


def compare(db, template, name):
    print(f"\n{name}\n\n| Search | LIKE | Index | Faster | Rows found, LIKE / index |\n|---|---:|---:|---:|---:|")
    for text, words in SEARCHES.items():
        params = {"query": search.build(text, db.postgres), "state": "all", "open_on": "1900-01-01 00:00:00", "open_only": False, "max_rows": 10}
        slow, a = measure(db, template.replace("{match}", like(words)), {k: v for k, v in params.items() if k != "query"})
        fast, b = measure(db, template.replace("{match}", search.MATCH[db.postgres]), params)
        print(f"| `{text}` | {slow:.1f} ms | {fast:.1f} ms | {slow / fast:.0f}x | {a:,} / {b:,} |", flush=True)


def plans(db, template):
    params = {"query": search.build("solar light", True), "state": "all", "open_on": "1900-01-01 00:00:00", "open_only": False, "max_rows": 10}
    for match in (like(SEARCHES["solar light"]), search.MATCH[True]):
        used = {k: v for k, v in params.items() if f":{k}" in template.replace("{match}", match)}
        print("\n" + "\n".join(r["QUERY PLAN"] for r in db.query("EXPLAIN (ANALYZE, COSTS OFF) " + template.replace("{match}", match), used)))


def run(db, copies=0):
    template = read_sql("search")
    n = db.query("SELECT COUNT(*) AS n FROM tender")[0]["n"]
    compare(db, template, f"{'PostgreSQL' if db.postgres else 'SQLite'}, {n:,} tenders")
    if not db.postgres:
        return
    plans(db, template)
    if copies:
        db.execute(f"""CREATE TEMP TABLE many AS SELECT t.ocid || '-' || n AS ocid, tender_id, source, stage, buyer_id, title, description,
                       value_inr, closing_at, superseded_by, search FROM tender t, generate_series(1, {copies}) n""")
        db.execute("CREATE INDEX ON many USING gin (search)")
        db.execute("ANALYZE many")
        db.execute("SET jit = off")
        compare(db, template.replace("FROM tender t", "FROM many t"), f"PostgreSQL, {n * copies:,} rows (every tender {copies} times)")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--copies", type=int, default=0)
    with connect(os.environ.get("DATABASE_URL") or "tenders.db") as db:
        run(db, p.parse_args().copies)


if __name__ == "__main__":
    main()
