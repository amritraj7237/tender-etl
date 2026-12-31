"""One small wrapper so the same SQL runs on PostgreSQL and on SQLite.

SQL is written once with :name parameters. SQLite takes them as they are, psycopg wants %(name)s.
"""
import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

SQL_DIR = Path(__file__).parent / "sql"


class ConnectError(Exception):
    pass


def read_sql(name):
    return (SQL_DIR / f"{name}.sql").read_text(encoding="utf-8")


def is_postgres(url):
    return url.startswith(("postgres://", "postgresql://"))


def safe_url(url):
    """The URL without the password, for messages."""
    return re.sub(r"//([^:/@]+):[^@]*@", r"//\1:***@", url).split("?")[0]


@contextmanager
def connect(url):
    if is_postgres(url):
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError:
            raise ConnectError('PostgreSQL needs psycopg: pip install "psycopg[binary]"') from None
        try:
            conn = psycopg.connect(url, row_factory=dict_row)
        except psycopg.OperationalError:
            raise ConnectError(f"Could not connect to {safe_url(url)}") from None
    else:
        conn = sqlite3.connect(url)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield Database(conn, postgres=is_postgres(url))
    finally:
        conn.close()


def _plain(value):
    """Give both databases the same Python types: dates as text, numbers as int or float."""
    if isinstance(value, datetime):
        return value.isoformat(" ", timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


class Database:
    def __init__(self, conn, postgres):
        self.conn = conn
        self.postgres = postgres

    def _sql(self, sql):
        return re.sub(r":([a-z_]+)", r"%(\1)s", sql.replace("%", "%%")) if self.postgres else sql

    def _columns(self, table):
        if self.postgres:
            return {r["column_name"] for r in self.query(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = :name", {"name": table})}
        return {r["name"] for r in self.query(f"PRAGMA table_info({table})")}

    def create_schema(self):
        existing = self._columns("tender")
        if existing and "bidder_count" not in existing:
            raise ConnectError("This database was made by an older version. Delete its tables, or the .db file, and run load again.")
        run = self.conn.execute if self.postgres else self.conn.executescript
        run(read_sql("schema"))
        run(read_sql("search_postgres" if self.postgres else "search_sqlite"))
        self.conn.commit()

    def execute(self, sql, params=None):
        return self.conn.execute(self._sql(sql), params) if params else self.conn.execute(sql)

    def many(self, sql, rows):
        if rows:
            self.conn.cursor().executemany(self._sql(sql), rows)

    def query(self, sql, params=None):
        return [{k: _plain(row[k]) for k in row.keys()} for row in self.execute(sql, params).fetchall()]

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    @contextmanager
    def transaction(self):
        """All or nothing: commit at the end, undo everything if anything fails."""
        try:
            yield self
        except BaseException:
            self.rollback()
            raise
        self.commit()
