import argparse
import os
import sys
from datetime import date
from pathlib import Path

from . import queries
from .db import ConnectError, connect, safe_url
from .load import link, load
from .quality import write_report
from .sources import SOURCES, FetchError, fetch

DATA, REPORTS, DEFAULT_DB = Path("data"), Path("reports"), "tenders.db"


class UsageError(Exception):
    pass


def rupees(value):
    """Indian digit grouping: 3073960 -> Rs 30,73,960."""
    if value is None:
        return "not given"
    text = str(value)
    head, tail = text[:-3], text[-3:]
    while head:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return f"Rs {tail}"


def table(headers, rows):
    """Print columns. Text goes left, numbers go right."""
    cells = [[str(c) for c in row] for row in rows]
    widths = [max(len(r[i]) for r in [headers, *cells]) for i in range(len(headers))]
    right = [all(isinstance(row[i], (int, float)) or str(row[i]).startswith("Rs ") or row[i] == "not given" for row in rows) for i in range(len(headers))]
    for row in [headers, *cells]:
        print("  ".join(c.rjust(w) if r else c.ljust(w) for c, w, r in zip(row, widths, right)).rstrip())


def short(text, width=52):
    return text if len(text) <= width else text[:width - 3].rstrip() + "..."


def as_date(text):
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise UsageError(f"'{text}' is not a date. Use YYYY-MM-DD.") from None


def cmd_fetch(args):
    for key in SOURCES:
        path = fetch(key, DATA, force=args.force)
        print(f"{key}: {path.as_posix()} ({path.stat().st_size:,} bytes)")


def cmd_load(args, db):
    files = {key: next((p for p in (DATA / f"{key}.jsonl.gz", DATA / f"{key}.jsonl") if p.exists()), None) for key in SOURCES}
    if not any(files.values()):
        raise UsageError("No data files yet. Run `python -m tender_etl fetch` first.")
    rows = []
    for key, path in files.items():
        if path:
            r = load(db, key, path)
            rows.append([SOURCES[key].state, r.read, r.new, r.changed, r.unchanged + r.stale, r.rejected])
    linked = link(db)
    table(["Source", "Read", "New", "Changed", "Unchanged", "Rejected"], rows)
    print(f"\n{linked.linked:,} tenders were re-issued under a new id and now point to the newer notice.")
    print(f"{linked.same_day_groups:,} notices are listed more than once on one day. Kept apart and flagged.")
    summary, details = write_report(db, REPORTS)
    print(f"\nData quality report: {summary.as_posix()} (every row: {details.as_posix()})")


def cmd_closing(args, db):
    as_of = as_date(args.as_of)
    need_data(db)
    rows = queries.closing(db, as_of, args.days, args.state)
    until = date.fromordinal(date.fromisoformat(as_of).toordinal() + args.days)
    print(f"{len(rows):,} tenders close between {as_of} and {until}")
    if rows:
        print()
        table(["Closes", "Days", "Value", "Tender", "Department", "Title"],
              [[r["closing_at"][:16], r["days_left"], rupees(r["value_inr"]), r["tender_id"], short(r["department"], 32), short(r["title"])]
               for r in rows[:args.limit]])
        if len(rows) > args.limit:
            print(f"... {len(rows) - args.limit:,} more, use --limit")
        if any(r["closing_basis"] == "bid opening" for r in rows):
            print("\nAssam does not publish a closing date. Its rows use the bid opening time, which is at or after closing.")
    else:
        newest = db.query("SELECT MAX(closing_at) AS d FROM tender")[0]["d"]
        print(f"The newest closing date in the database is {newest[:10]}. This is historical data, so use --as-of with an earlier date.")


def cmd_history(args, db):
    need_data(db)
    rows = queries.history(db, args.tender_id)
    if not rows:
        raise UsageError(f"No tender with the id {args.tender_id}")
    print(f"{rows[-1]['title']}\n")
    table(["Tender", "Published", "Closes", "Value", "Stage"],
          [[r["tender_id"], r["published_at"][:10], r["closing_at"][:10], rupees(r["value_inr"]), r["stage"] or ""] for r in rows])


def cmd_award_ratio(args, db):
    need_data(db)
    table(["Department", "Tenders", "Median award / estimate %", "Below 50%", "Above 150%"],
          [[short(r["department"], 48), r["tenders"], r["median_percent"], r["below_50"], r["above_150"]] for r in queries.award_ratio(db, args.min)])


def cmd_reissued(args, db):
    need_data(db)
    table(["Department", "Notices", "Replaced", "Share %"],
          [[short(r["department"], 48), r["notices"], r["replaced"], round(100 * r["replaced"] / r["notices"], 1)] for r in queries.reissued(db, args.min)[:args.limit]])


def need_data(db):
    if not db.query("SELECT COUNT(*) AS n FROM tender")[0]["n"]:
        raise UsageError("The database is empty. Run `python -m tender_etl load` first.")


def parser():
    p = argparse.ArgumentParser(prog="tender_etl", description="Public tender data from Assam and Himachal Pradesh, cleaned and queryable.")
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser("fetch", help="download the two data files into data/")
    c.add_argument("--force", action="store_true", help="download again even if the files are there")
    c.set_defaults(run=cmd_fetch)
    c = sub.add_parser("load", help="clean and load the files, link re-issued tenders, write the quality report")
    c.set_defaults(run=cmd_load)
    c = sub.add_parser("closing", help="tenders closing soon")
    c.add_argument("--as-of", default=date.today().isoformat(), metavar="YYYY-MM-DD", help="pretend it is this day (default: today)")
    c.add_argument("--days", type=int, default=14)
    c.add_argument("--state", choices=["all"] + [s.state for s in SOURCES.values()], default="all")
    c.add_argument("--limit", type=int, default=15)
    c.set_defaults(run=cmd_closing)
    c = sub.add_parser("history", help="every notice published for one tender")
    c.add_argument("tender_id")
    c.set_defaults(run=cmd_history)
    c = sub.add_parser("award-ratio", help="how awards compare with estimates, by department (Himachal Pradesh)")
    c.add_argument("--min", type=int, default=50, help="only departments with this many tenders")
    c.set_defaults(run=cmd_award_ratio)
    c = sub.add_parser("reissued", help="departments that publish the same tender again most often")
    c.add_argument("--min", type=int, default=100, help="only departments with this many notices")
    c.add_argument("--limit", type=int, default=10)
    c.set_defaults(run=cmd_reissued)
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    url = os.environ.get("DATABASE_URL") or DEFAULT_DB
    try:
        if args.command == "fetch":
            args.run(args)
        else:
            with connect(url) as db:
                db.create_schema()
                if args.command == "load":
                    print(f"Database: {safe_url(url)}\n")
                args.run(args, db)
    except (UsageError, FetchError, ConnectError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0
