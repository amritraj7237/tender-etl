"""The questions the database answers. The SQL is in the sql folder."""
from datetime import date, datetime, timedelta

from .db import read_sql
from .reissues import text_key
from .suppliers import looks_like_firm


def closing(db, as_of, days=14, state="all"):
    start = date.fromisoformat(as_of)
    rows = db.query(read_sql("closing"), {
        "day_start": f"{start} 00:00:00",
        "day_end": f"{start + timedelta(days=1)} 00:00:00",
        "window_end": f"{start + timedelta(days=days + 1)} 00:00:00",
        "state": state,
    })
    for row in rows:
        row["days_left"] = (datetime.fromisoformat(row["closing_at"]).date() - start).days
    return rows


def award_ratio(db, min_tenders=50):
    rows = db.query(read_sql("award_ratio"), {"min_tenders": min_tenders})
    for row in rows:
        row["median_percent"] = round(row["median_percent"], 1)
    return rows


def reissued(db, min_notices=100):
    return db.query(read_sql("reissued"), {"min_notices": min_notices})


def newest_closing(db, state="all"):
    return db.query("SELECT MAX(t.closing_at) AS d FROM tender t JOIN buyer b ON b.id = t.buyer_id WHERE :state = 'all' OR b.state = :state",
                    {"state": state})[0]["d"]


def history(db, tender_id):
    return db.query(read_sql("history"), {"tender_id": tender_id})


def _rounded(rows):
    for row in rows:
        for key, value in row.items():
            if value is not None and (key.endswith("_percent") or key.endswith("_share") or key in ("percent", "share")):
                row[key] = round(value, 1)
            elif value is not None and key.endswith("_inr"):
                row[key] = int(value)
    return rows


def departments(db, min_tenders=50):
    return _rounded(db.query(read_sql("departments"), {"min_tenders": min_tenders}))


def suppliers(db, department="all", firms_only=True):
    """Most wins first. A person's name can belong to several people, so those are left out unless asked for."""
    rows = _rounded(db.query(read_sql("suppliers"), {"department": department}))
    return [r for r in rows if not firms_only or looks_like_firm(r["name"])]


def award_departments(db):
    return [r["department"] for r in departments(db, min_tenders=1)]


def competition(db):
    return _rounded(db.query(read_sql("competition")))


def find_suppliers(db, text):
    """Suppliers whose name contains the text, ignoring case and punctuation. An exact name wins."""
    wanted = text_key(text)
    found = [r for r in suppliers(db, firms_only=False) if wanted and wanted in text_key(r["name"])]
    return [r for r in found if text_key(r["name"]) == wanted] or found


def supplier_profile(db, supplier_id):
    places = db.query(read_sql("supplier_places"), {"supplier_id": supplier_id})
    for row in places:
        row["share"] = 100 * row["wins"] / row["tenders"]
    return _rounded(places), _rounded(db.query(read_sql("supplier_wins"), {"supplier_id": supplier_id}))
