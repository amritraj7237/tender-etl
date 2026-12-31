import os
import uuid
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
