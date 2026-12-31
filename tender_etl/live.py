"""Live notices: World Bank financed tenders in India, from the World Bank's public API.

The list is read page by page, newest first. Every answer is saved as it came before anything else happens,
and a checkpoint is written after every page, so a stopped run continues from the next page:

  data/raw/worldbank/<run>/page-000500.json.gz    the answer for rows 500 and up, byte for byte
  data/raw/worldbank/checkpoint.json              what is done and what comes next
  data/worldbank.jsonl.gz                         all rows, for the load step. Replaced only by a complete run

Contact names, phone numbers, emails and addresses are not requested.
"""
import gzip
import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

from .sources import SOURCES, FetchError, write_manifest

FIELDS = ("id", "notice_type", "noticedate", "notice_status", "submission_deadline_date", "submission_deadline_time",
          "project_id", "project_name", "bid_reference_no", "bid_description", "procurement_group", "contact_organization")
# Sorted by id, which is newest first and never ties. In the default order notices of the same day change places between
# requests: on 31 December 2026 a full read had 7,723 rows but 7,721 notices, so two came twice and two never came.
QUERY = {"format": "json", "project_ctry_name": "India", "notice_type_exact": "Invitation for Bids", "srt": "id", "order": "desc",
         "fl": ",".join(FIELDS)}
CHECKPOINT_LIFE = timedelta(hours=24)   # the list has moved on by then, so a run that old starts again


@dataclass
class IngestResult:
    folder: Path
    pages: int
    rows: int
    total: int
    unseen: int     # notices the API counted but never sent, because the list changed during the run
    resumed: bool


def ingest(data_dir, client, page_size=500, max_pages=None, api=None, now=None, log=print):
    api = api or SOURCES["worldbank"].url
    now = now or datetime.now(timezone.utc)
    data_dir = Path(data_dir)
    raw = data_dir / "raw" / "worldbank"
    settings = {"url": f"{api}?{urlencode(QUERY)}", "page_size": page_size, "max_pages": max_pages}
    state = _unfinished(raw, settings, now)
    resumed = state is not None
    if resumed:
        log(f"Continuing the run of {state['started_at']} from row {state['next_row']:,}")
    else:
        state = settings | {"run": now.strftime("%Y%m%dT%H%M%S%fZ"), "started_at": now.isoformat(timespec="seconds"),
                            "next_row": 0, "total": 0, "done": False, "pages": []}
    folder = raw / state["run"]
    folder.mkdir(parents=True, exist_ok=True)

    while not state["done"]:
        start = state["next_row"]
        body = client.get(f"{settings['url']}&rows={page_size}&os={start}")
        rows, total = _read(body, start)
        name = f"page-{start:06d}.json.gz"
        _replace(folder / name, gzip.compress(body, mtime=0))
        state["pages"].append({"file": name, "rows": rows, "sha256": hashlib.sha256(body).hexdigest(), "fetched_at": now.isoformat(timespec="seconds")})
        state.update(next_row=start + rows, total=max(total, state["total"]))
        state["done"] = state["next_row"] >= total or len(state["pages"]) == max_pages
        _replace(raw / "checkpoint.json", json.dumps(state, indent=2).encode())
        log(f"rows {start + 1:,} to {start + rows:,} of {total:,}")

    path = data_dir / "worldbank.jsonl.gz"
    count = _join(folder, state["pages"], path)
    unseen = 0 if state["next_row"] < total else state["total"] - count
    write_manifest(data_dir, "worldbank", {
        "url": settings["url"], "rows": count, "unseen": unseen, "bytes": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "fetched_at": now.isoformat(timespec="seconds"), "raw": folder.relative_to(data_dir).as_posix()})
    return IngestResult(folder, len(state["pages"]), count, state["total"], unseen, resumed)


def _unfinished(raw, settings, now):
    """The checkpoint of a stopped run, if it is recent, for the same request, and every saved page is intact."""
    try:
        state = json.loads((raw / "checkpoint.json").read_text())
        usable = (not state["done"] and all(state[k] == v for k, v in settings.items())
                  and now - datetime.fromisoformat(state["started_at"]) < CHECKPOINT_LIFE)
        for page in state["pages"] if usable else ():
            if hashlib.sha256(gzip.decompress((raw / state["run"] / page["file"]).read_bytes())).hexdigest() != page["sha256"]:
                return None
        return state if usable else None
    except (OSError, EOFError, ValueError, KeyError):
        return None


def _read(body, start):
    """Return (rows on this page, rows in all). An answer that can't be right stops the run."""
    try:
        page = json.loads(body)
        rows, total = len(page["procnotices"]), int(page["total"])
    except (ValueError, KeyError, TypeError) as error:
        raise FetchError(f"The page at row {start} is not the expected JSON") from error
    if rows == 0 and start < total:
        raise FetchError(f"The API sent an empty page at row {start} of {total}")
    return rows, total


def _join(folder, pages, path):
    """Put all pages in one file, each notice once. Return how many there are."""
    notices = {}
    for page in pages:
        for notice in json.loads(gzip.decompress((folder / page["file"]).read_bytes()))["procnotices"]:
            notices.setdefault(notice.get("id") or len(notices), json.dumps(notice | {"fetched_at": page["fetched_at"]}))
    _replace(path, gzip.compress(("\n".join(notices.values()) + "\n").encode(), mtime=0))
    return len(notices)


def _replace(path, content):
    """Write next to the file first, so a crash never leaves half a file under the real name."""
    part = path.with_name(path.name + ".part")
    part.write_bytes(content)
    os.replace(part, path)
