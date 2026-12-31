"""Where the data comes from, how it is downloaded, and how it is read line by line."""
import gzip
import hashlib
import json
import os
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


class FetchError(Exception):
    pass


@dataclass(frozen=True)
class Source:
    key: str
    state: str
    url: str
    live: bool = False   # read page by page with `ingest`, not downloaded as one file with `fetch`


SOURCES = {
    "assam": Source("assam", "Assam", "https://data.open-contracting.org/en/publication/131/download?name=full.jsonl.gz"),
    "himachal": Source("himachal", "Himachal Pradesh", "https://data.open-contracting.org/en/publication/77/download?name=full.jsonl.gz"),
    "worldbank": Source("worldbank", "World Bank India", "https://search.worldbank.org/api/v2/procnotices", live=True),
}


def fetch(key, data_dir, url=None, force=False):
    """Download one file and return its path. A file already on disk is reused unless force is set.

    The download goes to a .part file first. It only replaces the old file after every line has been
    read, so a cut-off download or an error page can never destroy a good copy.
    """
    url = url or SOURCES[key].url
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / f"{key}.jsonl.gz"
    if path.exists() and not force:
        return path
    part = path.with_suffix(".part")
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "tender-etl"})
        with urllib.request.urlopen(request, timeout=60) as response, part.open("wb") as out:
            while chunk := response.read(1 << 16):
                out.write(chunk)
        rows = sum(1 for _ in _lines(part, gzip.open))
        with gzip.open(part, "rb") as f:
            if not isinstance(json.loads(f.readline() or b"null"), dict):
                raise ValueError("the first line is not a JSON object")
    except (urllib.error.URLError, OSError, EOFError, ValueError, zlib.error) as error:
        part.unlink(missing_ok=True)
        raise FetchError(f"Could not download {key}: {error}") from error
    os.replace(part, path)
    write_manifest(data_dir, key, {
        "url": url, "rows": rows, "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
    return path


def write_manifest(data_dir, key, entry):
    path = data_dir / "manifest.json"
    manifest = json.loads(path.read_text()) if path.exists() else {}
    manifest[key] = entry
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def _lines(path, opener):
    with opener(path, "rb") as f:
        yield from f


def read_rows(path):
    """Yield (line number, parsed object). The object is None when the line is not a JSON object."""
    path = Path(path)
    for number, line in enumerate(_lines(path, gzip.open if path.suffix == ".gz" else open), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        yield number, row if isinstance(row, dict) else None
