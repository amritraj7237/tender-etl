"""Load one file into the database. Running it twice changes nothing."""
import hashlib
from dataclasses import astuple, dataclass

from .normalise import Issue, normalise
from .reissues import Notice, link_reissues, text_key
from .sources import read_rows
from .suppliers import supplier_key

UPSERT_TENDER = """
INSERT INTO tender (ocid, tender_id, source, buyer_id, title, description, reference, value_inr, bidder_count, published_at, closing_at,
                    closing_basis, stage, release_date, content_hash)
VALUES (:ocid, :tender_id, :source, :buyer_id, :title, :description, :reference, :value_inr, :bidder_count, :published_at, :closing_at,
        :closing_basis, :stage, :release_date, :content_hash)
ON CONFLICT (ocid) DO UPDATE SET
    tender_id = excluded.tender_id, source = excluded.source, buyer_id = excluded.buyer_id, title = excluded.title,
    description = excluded.description, bidder_count = excluded.bidder_count, reference = excluded.reference, value_inr = excluded.value_inr, published_at = excluded.published_at,
    closing_at = excluded.closing_at, closing_basis = excluded.closing_basis, stage = excluded.stage,
    release_date = excluded.release_date, content_hash = excluded.content_hash"""

INSERT_VERSION = """
INSERT INTO tender_version (ocid, version_no, release_date, title, value_inr, published_at, closing_at, stage, content_hash)
VALUES (:ocid, :version_no, :release_date, :title, :value_inr, :published_at, :closing_at, :stage, :content_hash)"""

INSERT_ISSUE = """
INSERT INTO issue (source, raw_id, reason, severity, detail) VALUES (:source, :raw_id, :reason, :severity, :detail)"""


@dataclass
class LoadResult:
    read: int = 0
    new: int = 0
    changed: int = 0
    unchanged: int = 0
    stale: int = 0      # an older version of something already loaded
    rejected: int = 0


@dataclass
class LinkResult:
    linked: int
    same_day_groups: int


def content_hash(tender):
    """Changes when anything about the tender changes, except the date the file was released."""
    fields = [v for v in astuple(tender) if v is not tender.release_date]
    return hashlib.sha256(repr(fields).encode()).hexdigest()


def load(db, source, path):
    result = LoadResult()
    tenders, issues = [], {}
    for line_no, row in read_rows(path):
        result.read += 1
        if row is None:
            tender, found = None, [Issue(source, f"line {line_no}", "not_json", "")]
        else:
            tender, found = normalise(source, row, line_no)
        if tender is None:
            result.rejected += 1
            issues[found[0].raw_id] = found
        else:
            tenders.append((tender, found))

    # Oldest release first, so the newest version of each tender is the one left in the table.
    tenders.sort(key=lambda pair: pair[0].release_date)
    with db.transaction():
        stored = {r["ocid"]: (r["content_hash"], r["release_date"])
                  for r in db.query("SELECT ocid, content_hash, release_date FROM tender WHERE source = :source", {"source": source})}
        seen = {}
        for r in db.query("SELECT v.ocid, v.content_hash FROM tender_version v JOIN tender t ON t.ocid = v.ocid "
                          "WHERE t.source = :source ORDER BY v.ocid, v.version_no", {"source": source}):
            seen.setdefault(r["ocid"], []).append(r["content_hash"])

        write, versions, touched = {}, [], []
        for tender, found in tenders:
            digest = content_hash(tender)
            old_hash, old_date = stored.get(tender.ocid, (None, ""))
            if digest == old_hash:
                result.unchanged += 1
                if tender.release_date > old_date:
                    touched.append({"ocid": tender.ocid, "release_date": tender.release_date})
                    stored[tender.ocid] = digest, tender.release_date
                continue
            already_seen = digest in seen.get(tender.ocid, [])
            if old_hash and (tender.release_date < old_date or (already_seen and tender.release_date == old_date)):
                result.stale += 1
                continue
            if old_hash:
                result.changed += 1
            else:
                result.new += 1
            seen.setdefault(tender.ocid, []).append(digest)
            stored[tender.ocid] = digest, tender.release_date
            values = vars(tender) | {"buyer_id": buyer_id(tender), "content_hash": digest}
            values.pop("awards")
            write[tender.ocid] = tender, values
            versions.append(values | {"version_no": len(seen[tender.ocid])})
            issues[tender.tender_id] = found

        write_tenders(db, [values for _, values in write.values()])
        db.many("UPDATE tender SET release_date = :release_date WHERE ocid = :ocid", touched)
        db.many(INSERT_VERSION, [pick(v, INSERT_VERSION) for v in versions])
        write_awards(db, [tender for tender, _ in write.values()])
        db.many("DELETE FROM issue WHERE source = :source AND raw_id = :raw_id",
                [{"source": source, "raw_id": raw_id} for raw_id in issues])
        db.many(INSERT_ISSUE, [vars(i) for found in issues.values() for i in found])
    return result


def buyer_id(tender):
    return f"{tender.state}:{text_key(tender.buyer_name)}"


def pick(values, sql):
    """Only the parameters this statement uses."""
    return {k: v for k, v in values.items() if f":{k}" in sql}


def write_tenders(db, rows):
    buyers = {r["buyer_id"]: {"id": r["buyer_id"], "state": r["state"], "name": r["buyer_name"], "department": r["department"]} for r in rows}
    db.many("INSERT INTO buyer (id, state, name, department) VALUES (:id, :state, :name, :department) ON CONFLICT (id) DO NOTHING",
            list(buyers.values()))
    db.many(UPSERT_TENDER, [pick(r, UPSERT_TENDER) for r in rows])


def write_awards(db, tenders):
    suppliers = {supplier_key(a.supplier): a.supplier for t in tenders for a in t.awards if a.supplier}
    db.many("INSERT INTO supplier (id, name) VALUES (:id, :name) ON CONFLICT (id) DO NOTHING",
            [{"id": key, "name": name} for key, name in suppliers.items()])
    db.many("DELETE FROM award WHERE ocid = :ocid", [{"ocid": t.ocid} for t in tenders])
    db.many("INSERT INTO award (ocid, award_no, supplier_id, amount_inr, award_date) "
            "VALUES (:ocid, :award_no, :supplier_id, :amount_inr, :award_date)",
            [{"ocid": t.ocid, "award_no": a.award_no, "supplier_id": supplier_key(a.supplier) if a.supplier else None,
              "amount_inr": a.amount_inr, "award_date": a.award_date} for t in tenders for a in t.awards])


def link(db):
    """Work out which tenders were re-issued. Uses every tender in the database, not only the last file."""
    rows = db.query("SELECT ocid, tender_id, source, buyer_id, title, reference, value_inr, published_at, stage, superseded_by FROM tender")
    links, same_day = link_reissues([Notice(*(r[f] for f in Notice._fields)) for r in rows])
    by_ocid = {r["ocid"]: r for r in rows}
    with db.transaction():
        db.many("UPDATE tender SET superseded_by = :new WHERE ocid = :ocid",
                [{"ocid": r["ocid"], "new": links.get(r["ocid"])} for r in rows if r["superseded_by"] != links.get(r["ocid"])])
        db.execute("DELETE FROM issue WHERE reason = 'same_day_repeat'")
        db.many(INSERT_ISSUE, [
            vars(Issue(by_ocid[o]["source"], by_ocid[o]["tender_id"], "same_day_repeat",
                       "same as " + ", ".join(by_ocid[other]["tender_id"] for other in group if other != o)))
            for group in same_day for o in group])
    return LinkResult(len(links), len(same_day))
