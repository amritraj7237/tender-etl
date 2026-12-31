"""Keyword search over titles and descriptions, with the full text index of either database.

  solar light          both words, in any form (lights, lighting)
  "street light"       side by side
  cctv OR television   either one. OR joins only its two neighbours
  -servicing           leave these out
"""
import re

from .db import read_sql

TERM = re.compile(r'(-?)(?:"([^"]*)"|(\S+))')
SMALL_WORDS = set("a an and at by for from in is it of on or the to with".split())   # ignored, unless inside quotes
MATCH = {
    False: "t.ocid IN (SELECT ocid FROM tender_search WHERE tender_search MATCH :query)",
    True: "t.search @@ to_tsquery('tender_english', :query)",
}


class SearchError(Exception):
    pass


def parse(text):
    """Return (groups, left out). Every group must match, and a group matches when one of its phrases does."""
    groups, left_out, joining = [], [], False
    for minus, quoted, plain in TERM.findall(text):
        if plain == "OR" and not minus:
            joining = bool(groups)
            continue
        words = re.findall(r"[^\W_]+", (quoted or plain).lower())
        if not words or (len(words) == 1 and words[0] in SMALL_WORDS):
            continue
        if minus:
            left_out.append(words)
        elif joining:
            groups[-1].append(words)
        else:
            groups.append([words])
        joining = False
    if not groups:
        raise SearchError("Give at least one word to look for.")
    return groups, left_out


def build(text, postgres):
    """The query in the language of the database. Only letters and digits get this far, so nothing can be injected."""
    groups, left_out = parse(text)
    if postgres:
        def phrase(words): return "(" + " <-> ".join(words) + ")"
        found = " & ".join("(" + " | ".join(map(phrase, g)) + ")" for g in groups)
        return found + "".join(f" & !{phrase(p)}" for p in left_out)
    def phrase(words): return '"' + " ".join(words) + '"'
    found = "(" + " AND ".join("(" + " OR ".join(map(phrase, g)) + ")" for g in groups) + ")"
    return found + (" NOT (" + " OR ".join(map(phrase, left_out)) + ")" if left_out else "")


def _query(db, text, state, open_on, limit):
    return read_sql("search").replace("{match}", MATCH[db.postgres]), {
        "query": build(text, db.postgres), "state": state, "open_on": f"{open_on or '1900-01-01'} 00:00:00",
        "open_only": open_on is not None, "max_rows": limit}


def search(db, text, state="all", open_on=None, limit=1000):
    """Return (rows, number of matches). Newest deadline first. A notice that was re-issued is left out."""
    rows = db.query(*_query(db, text, state, open_on, limit))
    return rows, rows[0]["total"] if rows else 0


def explain(db, text, state="all", open_on=None, limit=1000):
    """How the database runs the search. PostgreSQL runs it and measures it, SQLite only shows its plan."""
    sql, params = _query(db, text, state, open_on, limit)
    rows = db.query(("EXPLAIN ANALYZE " if db.postgres else "EXPLAIN QUERY PLAN ") + sql, params)
    return [r["QUERY PLAN" if db.postgres else "detail"] for r in rows]


def index(db):
    """Get the text index ready after a load.

    SQLite: fill it from the tender table. PostgreSQL keeps its own up to date, but puts new rows in a waiting list
    that every search reads in full, so sort them in now. Then refresh the statistics: without them neither database
    knows that a word is rare, and it reads every tender instead.
    """
    with db.transaction():
        if db.postgres:
            db.execute("SELECT gin_clean_pending_list('tender_search')")
        else:
            db.execute("DELETE FROM tender_search")
            db.execute("INSERT INTO tender_search (ocid, title, description) SELECT ocid, title, description FROM tender")
        for table in ("tender", "buyer", "supplier", "award"):
            db.execute(f"ANALYZE {table}")
