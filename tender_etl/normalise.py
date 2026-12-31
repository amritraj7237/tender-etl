"""Turn one raw row from either state into one Tender, and say what was wrong with it.

The two files use the same standard (OCDS) but not the same habits:

              Himachal Pradesh           Assam
  dates       2016-12-06T17:00:00Z       2016-12-28 18:00:00 (day and month swapped when the day is 1 to 12)
  closing     tenderPeriod.endDate       not given, so the bid opening date is used
  value       number                     number, or text such as "30,73,960"
  awards      yes                        no, only a stage such as "AOC"
"""
import re
from dataclasses import dataclass, field
from datetime import datetime

from .sources import SOURCES


@dataclass(frozen=True)
class Reason:
    severity: str   # rejected = not loaded, flagged = loaded with a warning, repaired = loaded after a fix
    meaning: str


REASONS = {
    "not_json": Reason("rejected", "The line is not a JSON object."),
    "id_missing": Reason("rejected", "There is no tender id, so the row can not be tracked."),
    "title_missing": Reason("rejected", "The title is empty."),
    "buyer_missing": Reason("rejected", "The buyer is empty."),
    "published_date_unreadable": Reason("rejected", "The published date is missing or not a date."),
    "closing_date_unreadable": Reason("rejected", "The closing date is missing or not a date."),
    "closes_before_published": Reason("rejected", "The tender closes before it was published, so one date is wrong."),
    "test_tender": Reason("rejected", "The title says it is a test tender."),
    "value_missing": Reason("flagged", "No estimated value. Stored as empty."),
    "value_zero": Reason("flagged", "The estimated value is 0. Stored as empty, so averages stay right."),
    "value_placeholder": Reason("flagged", "The estimated value is between Rs 1 and Rs 999. Stored as empty."),
    "value_unreadable": Reason("flagged", "The estimated value is not a positive number. Stored as empty."),
    "value_very_large": Reason("flagged", "The estimated value is Rs 500 crore or more. Kept, but check it by hand."),
    "award_value_missing": Reason("flagged", "An award has no value. Stored as empty."),
    "award_value_zero": Reason("flagged", "An award has the value 0. Stored as empty."),
    "award_value_placeholder": Reason("flagged", "An award is between Rs 1 and Rs 999. Stored as empty."),
    "award_value_unreadable": Reason("flagged", "An award value is not a positive number. Stored as empty."),
    "award_date_missing": Reason("flagged", "There is an award but no award date."),
    "supplier_placeholder": Reason("flagged", 'The supplier name is a filler such as "contractor". Stored as empty.'),
    "same_day_repeat": Reason("flagged", "The same notice is listed twice on one day. Both are kept, a person should check."),
    "published_date_swapped": Reason("repaired", "The source swapped day and month in the published date. Swapped back."),
}

SMALLEST_REAL_VALUE = 1_000
VERY_LARGE_VALUE = 5_000_000_000
EMPTY_WORDS = {"", "na", "n/a", "nil", "none", "null", "-"}
SUPPLIER_FILLERS = EMPTY_WORDS | {"contractor", "bidder", "supplier"}
TEST_TITLE = re.compile(r"\W*(test|testing|dummy|demo) tender\b", re.IGNORECASE)


@dataclass(frozen=True)
class Award:
    award_no: int
    supplier: str | None
    amount_inr: int | None
    award_date: str | None


@dataclass(frozen=True)
class Tender:
    ocid: str
    tender_id: str
    source: str
    state: str
    buyer_name: str
    department: str
    title: str
    reference: str | None
    value_inr: int | None
    published_at: str
    closing_at: str
    closing_basis: str
    stage: str | None
    release_date: str
    awards: tuple[Award, ...] = ()


@dataclass
class Issue:
    source: str
    raw_id: str
    reason: str
    detail: str
    severity: str = field(init=False)

    def __post_init__(self):
        self.severity = REASONS[self.reason].severity


class _Rejected(Exception):
    pass


def clean(value):
    """Collapse spaces. Return None for empty text and for fillers such as NA."""
    text = " ".join(str(value).split()) if value is not None else ""
    return None if text.lower() in EMPTY_WORDS else text


def parse_amount(raw):
    """Return (whole rupees or None, reason or None)."""
    text = clean(raw)
    if text is None:
        return None, "value_missing"
    try:
        amount = round(float(text.replace(",", "")))
    except (ValueError, OverflowError):
        return None, "value_unreadable"
    if amount < 0:
        return None, "value_unreadable"
    if amount == 0:
        return None, "value_zero"
    if amount < SMALLEST_REAL_VALUE:
        return None, "value_placeholder"
    return amount, None


def _date(raw, *formats):
    for fmt in formats:
        try:
            return datetime.strptime(str(raw), fmt)
        except ValueError:
            pass
    return None


def _assam_published(raw):
    """Return (date, was it swapped).

    Day and month are swapped in the source whenever the day can be read as a month. The evidence is in
    the README: 6,518 tenders open before they are published if the dates are read as written, and 1 does
    after this fix.
    """
    date = _date(raw, "%Y-%m-%d %H:%M:%S")
    if date and date.day <= 12 and date.day != date.month:
        return date.replace(month=date.day, day=date.month), True
    return date, False


def normalise(source, row, line_no=0):
    """Return (Tender or None, issues). None means the row was rejected."""
    state = SOURCES[source].state
    raw = row.get("tender") or {}
    tender_id, ocid = clean(raw.get("id")), clean(row.get("ocid"))
    raw_id = tender_id if tender_id and ocid else f"line {line_no}"
    found = {}

    def note(reason, detail=""):
        if reason in found:
            detail = f"{found[reason].detail}; {detail}"
        found[reason] = Issue(source, raw_id, reason, detail)

    def require(value, reason, detail=""):
        if not value:
            note(reason, detail)
            raise _Rejected
        return value

    try:
        require(tender_id and ocid, "id_missing")
        title = require(clean(raw.get("title")), "title_missing")
        buyer = require(clean((row.get("buyer") or {}).get("name")), "buyer_missing")
        require(not TEST_TITLE.match(title), "test_tender", title)

        raw_published = raw.get("datePublished")
        if source == "assam":
            published, swapped = _assam_published(raw_published)
            raw_closing, basis = (raw.get("bidOpening") or {}).get("date"), "bid opening"
            closing = _date(raw_closing, "%d-%m-%Y %H:%M")
        else:
            published, swapped = _date(raw_published, "%Y-%m-%dT%H:%M:%SZ"), False
            raw_closing, basis = (raw.get("tenderPeriod") or {}).get("endDate"), "closing date"
            closing = _date(raw_closing, "%Y-%m-%dT%H:%M:%SZ")
        require(published, "published_date_unreadable", str(raw_published))
        require(closing, "closing_date_unreadable", str(raw_closing))
        require(published <= closing, "closes_before_published", f"published {raw_published}, {basis} {raw_closing}")
        if swapped:
            note("published_date_swapped", f"{raw_published} read as {published:%d %b %Y}")
    except _Rejected:
        return None, list(found.values())

    raw_value = (raw.get("value") or {}).get("amount")
    value, problem = parse_amount(raw_value)
    if problem:
        note(problem, "" if raw_value is None else str(raw_value))
    elif value >= VERY_LARGE_VALUE:
        note("value_very_large", str(value))

    awards = _awards(row, note)
    stage = clean(raw.get("stage"))
    return Tender(
        ocid=ocid, tender_id=tender_id, source=source, state=state, buyer_name=buyer,
        department=buyer.split("||")[0].strip(), title=title, reference=clean(raw.get("externalReference")),
        value_inr=value, published_at=str(published), closing_at=str(closing), closing_basis=basis,
        stage="Awarded" if awards or stage == "AOC" else stage, release_date=str(row.get("date") or ""), awards=awards,
    ), list(found.values())


def _awards(row, note):
    raw_awards = row.get("awards") or []
    raw_date = (row.get("award") or {}).get("date")
    date = _date(raw_date, "%Y-%m-%dT%H:%M:%SZ")
    if raw_awards and not date:
        note("award_date_missing", "" if raw_date is None else str(raw_date))
    awards = []
    for number, raw in enumerate(raw_awards, start=1):
        raw_amount = (raw.get("value") or {}).get("amount")
        amount, problem = parse_amount(raw_amount)
        if problem:
            note("award_" + problem, f"award {number}: {raw_amount}")
        suppliers = raw.get("suppliers") or [{}]
        name = clean(suppliers[0].get("name"))
        if name is None or name.lower() in SUPPLIER_FILLERS:
            note("supplier_placeholder", f"award {number}: {suppliers[0].get('name')}")
            name = None
        awards.append(Award(number, name, amount, f"{date:%Y-%m-%d}" if date else None))
    return tuple(awards)
