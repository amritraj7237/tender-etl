import gzip
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tender_etl import sources


@pytest.fixture
def server():
    """A real local web server, so the download code is tested without the internet."""
    state = {"status": 200, "body": gzip.compress(b'{"ocid": "a"}\n{"ocid": "b"}\n'), "hits": 0}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state["hits"] += 1
            self.send_response(state["status"])
            self.end_headers()
            self.wfile.write(state["body"])

        def log_message(self, *args):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{httpd.server_port}/full.jsonl.gz"
    yield state
    httpd.shutdown()
    httpd.server_close()


def test_download_is_kept_with_a_checksum(server, tmp_path):
    path = sources.fetch("assam", tmp_path, url=server["url"])
    assert path.read_bytes() == server["body"]
    entry = json.loads((tmp_path / "manifest.json").read_text())["assam"]
    assert entry["rows"] == 2
    assert entry["url"] == server["url"]
    assert len(entry["sha256"]) == 64


def test_second_fetch_uses_the_file_on_disk(server, tmp_path):
    sources.fetch("assam", tmp_path, url=server["url"])
    sources.fetch("assam", tmp_path, url=server["url"])
    assert server["hits"] == 1
    sources.fetch("assam", tmp_path, url=server["url"], force=True)
    assert server["hits"] == 2


@pytest.mark.parametrize("status, body", [(500, b"oops"), (200, b"<html>maintenance</html>"), (200, gzip.compress(b"{}\n" * 5000)[:-20]), (200, gzip.compress(b""))])
def test_a_bad_download_never_replaces_a_good_file(server, tmp_path, status, body):
    path = sources.fetch("assam", tmp_path, url=server["url"])
    good = path.read_bytes()
    server.update(status=status, body=body)
    with pytest.raises(sources.FetchError):
        sources.fetch("assam", tmp_path, url=server["url"], force=True)
    assert path.read_bytes() == good
    assert sorted(p.name for p in tmp_path.iterdir()) == ["assam.jsonl.gz", "manifest.json"]
