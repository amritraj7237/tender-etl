import os
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from tender_etl import db as database

FIXTURES = Path(__file__).parent / "fixtures"
PG_URL = os.environ.get("TENDER_TEST_PG_URL")


@pytest.fixture
def fixtures():
    return FIXTURES


@pytest.fixture(params=["sqlite", "postgres"])
def db(request, tmp_path):
    """An empty database. Every test that uses it runs on SQLite and on PostgreSQL."""
    if request.param == "sqlite":
        with database.connect(str(tmp_path / "t.db")) as conn:
            conn.create_schema()
            yield conn
        return
    if not PG_URL:
        pytest.skip("set TENDER_TEST_PG_URL to run the PostgreSQL half")
    schema = "t_" + uuid.uuid4().hex[:12]
    with database.connect(PG_URL) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        conn.execute(f"SET search_path TO {schema}")
        conn.create_schema()
        yield conn
        conn.rollback()
        conn.execute(f"DROP SCHEMA {schema} CASCADE")
        conn.commit()


@pytest.fixture
def web():
    """A real local web server. Set web.answer to a function: path -> (status, headers, body)."""
    class Web:
        def __init__(self):
            self.paths = []
            self.robots = (404, {}, b"")
            self.answer = lambda path: (200, {}, b"ok")

        def asked(self):
            return [p for p in self.paths if p != "/robots.txt"]

    state = Web()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state.paths.append(self.path)
            state.agent = self.headers["User-Agent"]
            status, headers, body = state.robots if self.path == "/robots.txt" else state.answer(self.path)
            self.send_response(status)
            for name, value in ({"Content-Length": str(len(body))} | headers).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    state.url = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()
    server.server_close()


@pytest.fixture
def clock():
    """Time that only moves when the code sleeps, so waiting can be tested without waiting."""
    class Clock:
        now = 1000.0

        def __init__(self):
            self.sleeps = []

        def time(self):
            return self.now

        def sleep(self, seconds):
            self.sleeps.append(seconds)
            self.now += seconds

    return Clock()
