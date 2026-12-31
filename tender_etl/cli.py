import argparse
import os
import sys
from datetime import date
from pathlib import Path

from . import queries, search
from .client import Client
from .db import ConnectError, connect, safe_url
from .live import ingest
from .load import link, load
from .quality import write_report
from .sources import SOURCES, FetchError, fetch
from .suppliers import looks_like_firm

DATA, REPORTS, DEFAULT_DB = Path("data"), Path("reports"), "tenders.db"
ENOUGH = 5   # a median of fewer tenders says nothing about a supplier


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
    right = [all(isinstance(row[i], (int, float)) or str(row[i]).startswith("Rs ") or row[i] in ("not given", "") for row in rows) for i in range(len(headers))]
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
    for key in (s.key for s in SOURCES.values() if not s.live):
        path = fetch(key, DATA, force=args.force)
        print(f"{key}: {path.as_posix()} ({path.stat().st_size:,} bytes)")


def cmd_ingest(args):
    if args.pages is not None and args.pages < 1:
        raise UsageError("--pages must be 1 or more")
    print("World Bank notices for India, invitations for bids. One request a second at most.")
    result = ingest(DATA, Client(), max_pages=args.pages)
    print(f"\n{result.rows:,} notices saved to {(DATA / 'worldbank.jsonl.gz').as_posix()}. The raw answers are in {result.folder.as_posix()}")
    if result.unseen:
        print(f"The list changed during the run, so {result.unseen:,} more may be missing. Run it again to get them.")
    print("Next: python -m tender_etl load")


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
    search.index(db)
    table(["Source", "Read", "New", "Changed", "Unchanged", "Rejected"], rows)
    print(f"\n{linked.linked:,} tenders were re-issued under a new id and now point to the newer notice.")
    print(f"{linked.same_day_groups:,} notices are listed more than once on one day. Kept apart and flagged.")
    summary, details = write_report(db, REPORTS)
    print(f"\nData quality report: {summary.as_posix()} (every row: {details.as_posix()})")
    if files["worldbank"]:
        print(f"Live notices have their own: {(REPORTS / 'data_quality_live.md').as_posix()}")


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
        if any(r["closing_at"].endswith("00:00:00") for r in rows[:args.limit]):
            print("\n00:00 means the notice gives no time, so check the notice itself.")
    else:
        newest = queries.newest_closing(db, args.state)
        if newest and newest[:10] < as_of:
            where = "in the database" if args.state == "all" else f"for {args.state}"
            print(f"The newest closing date {where} is {newest[:10]}. This is historical data, so use --as-of with an earlier date.")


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


def percent_range(row):
    return f"{row['low_percent']} to {row['high_percent']}" if row["priced"] >= ENOUGH else ""


def cmd_bidders(args, db):
    need_data(db)
    if args.supplier:
        return one_supplier(args, db)
    department = "all"
    if args.department:
        names = queries.award_departments(db)
        matches = [n for n in names if n.lower() == args.department.lower()] or [n for n in names if args.department.lower() in n.lower()]
        if len(matches) != 1:
            raise UsageError(f"--department must match one of: {', '.join(matches or names)}")
        department = matches[0]

    print("Who wins, by department. A win is an awarded tender that names the supplier.\n")
    rows = queries.departments(db, 1 if args.department else args.min)
    rows = [r for r in rows if department in ("all", r["department"])]
    table(["Department", "Tenders", "Suppliers", "Won twice or more", "Their share %", "Top 5 share %"],
          [[short(r["department"], 40), r["tenders"], r["suppliers"], r["repeat_winners"], r["repeat_share"], r["top5_share"]] for r in rows])

    if department == "all":
        print("\nBidders and price. Tenders with a single award.\n")
        table(["Bidders", "Tenders", "Median award / estimate %"],
              [["6 or more" if r["bidders"] == 6 else str(r["bidders"]), r["tenders"], r["median_percent"]] for r in queries.competition(db)])

    everyone = queries.suppliers(db, department, firms_only=False)
    shown = everyone if args.all_names else [r for r in everyone if looks_like_firm(r["name"])]
    where = "" if department == "all" else f" in {department}"
    print(f"\n{'Suppliers' if args.all_names else 'Firms'} with the most wins{where}\n")
    share = department != "all" and rows[0]["tenders"]
    table(["Name", "Wins", "Share %" if share else "Departments", "Awarded", "Priced", "Median award / estimate %", "Middle half"],
          [[short(r["name"], 40), r["wins"], round(100 * r["wins"] / share, 1) if share else r["departments"], rupees(r["awarded_inr"]),
            r["priced"], r["median_percent"] if r["priced"] >= ENOUGH else "", percent_range(r)] for r in shown[:args.limit]])
    if not args.all_names:
        print(f"\n{len(everyone) - len(shown):,} of {len(everyone):,} supplier names look like a person's name, and one name can be several people.")
        print("They count in the department table but are not listed here. Use --all-names to see them.")


def one_supplier(args, db):
    found = queries.find_suppliers(db, args.supplier)
    if not found:
        raise UsageError(f"No supplier name contains '{args.supplier}'")
    if len(found) > 1:
        print(f"{len(found):,} suppliers match. Use a longer part of the name.\n")
        return table(["Name", "Wins", "Departments"], [[r["name"], r["wins"], r["departments"]] for r in found[:args.limit]])
    one = found[0]
    places, wins = queries.supplier_profile(db, one["id"])
    print(f"{one['name']}: {one['wins']} wins, {rupees(one['awarded_inr'])} awarded")
    if one["priced"] >= ENOUGH:
        print(f"Award / estimate: median {one['median_percent']}%, middle half {percent_range(one)}, from {one['priced']} tenders with a single award")
    print()
    table(["Department", "Wins", "Awarded tenders", "Share %"], [[short(p["department"], 40), p["wins"], p["tenders"], p["share"]] for p in places])
    print()
    table(["Closed", "Tender", "Estimate", "Award", "%", "Bidders", "Title"],
          [[w["closing_at"][:10], w["tender_id"], rupees(w["value_inr"]), rupees(w["amount_inr"]), "" if w["percent"] is None else w["percent"],
            w["bidder_count"] or "", short(w["title"], 44)] for w in wins[:args.limit]])


def cmd_search(args, db):
    need_data(db)
    text, open_on = " ".join(args.words), as_date(args.open_on) if args.open_on else None
    if args.explain:
        return print("\n".join(search.explain(db, text, args.state, open_on, args.limit)))
    rows, total = search.search(db, text, args.state, open_on, args.limit)
    print("1 tender matches" if total == 1 else f"{total:,} tenders match")
    if rows:
        print()
        table(["Closes", "Value", "Tender", "Department", "Title"],
              [[r["closing_at"][:10], rupees(r["value_inr"]), r["tender_id"], short(r["department"], 32), short(r["title"], 60)] for r in rows])
        if total > len(rows):
            print(f"... {total - len(rows):,} more, use --limit")


def need_data(db):
    if not db.query("SELECT COUNT(*) AS n FROM tender")[0]["n"]:
        raise UsageError("The database is empty. Run `python -m tender_etl load` first.")


def parser():
    p = argparse.ArgumentParser(prog="tender_etl", description="Public Indian tender data, cleaned and queryable: two state archives and a live feed.")
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser("fetch", help="download the two data files into data/")
    c.add_argument("--force", action="store_true", help="download again even if the files are there")
    c.set_defaults(run=cmd_fetch)
    c = sub.add_parser("ingest", help="download live notices from the World Bank API, page by page")
    c.add_argument("--pages", type=int, metavar="N", help="only the newest N pages of 500 (default: all)")
    c.set_defaults(run=cmd_ingest)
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
    c = sub.add_parser("bidders", help="who wins, how often, and at what price (Himachal Pradesh)")
    c.add_argument("--department", help="only this department, or a part of its name")
    c.add_argument("--supplier", help="one supplier, or a part of its name")
    c.add_argument("--min", type=int, default=50, help="only departments with this many awarded tenders")
    c.add_argument("--limit", type=int, default=10)
    c.add_argument("--all-names", action="store_true", help="also list names that look like a person")
    c.set_defaults(run=cmd_bidders)
    c = sub.add_parser("search", help="find tenders by words in the title or description", formatter_class=argparse.RawDescriptionHelpFormatter, description=search.__doc__)
    c.add_argument("words", nargs="+", help="put the whole search in quotes")
    c.add_argument("--state", choices=["all"] + [s.state for s in SOURCES.values()], default="all")
    c.add_argument("--open-on", metavar="YYYY-MM-DD", help="only tenders still open on this day")
    c.add_argument("--limit", type=int, default=10)
    c.add_argument("--explain", action="store_true", help="show how the database runs the search")
    c.set_defaults(run=cmd_search)
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    url = os.environ.get("DATABASE_URL") or DEFAULT_DB
    try:
        if args.command in ("fetch", "ingest"):
            args.run(args)
        else:
            with connect(url) as db:
                db.create_schema()
                if args.command == "load":
                    print(f"Database: {safe_url(url)}\n")
                args.run(args, db)
    except (UsageError, FetchError, ConnectError, search.SearchError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0
