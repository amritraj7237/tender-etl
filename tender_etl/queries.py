"""The questions the database answers. The SQL is in the sql folder."""
from datetime import date, datetime, timedelta

from .db import read_sql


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


def history(db, tender_id):
    return db.query(read_sql("history"), {"tender_id": tender_id})
