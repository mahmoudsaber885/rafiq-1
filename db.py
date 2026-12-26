# -*- coding: utf-8 -*-
"""Database backend for Rafiq.

Local default: SQLite file (RAFIQ_DB / rafiq.db).
Hosted (Render + Neon): set DATABASE_URL to a PostgreSQL connection string and
the same memory.py code runs against Postgres via psycopg.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("RAFIQ_DB", str(BASE_DIR / "rafiq.db")))

_pg_lock = threading.RLock()
_pg_conn = None


def database_url() -> str:
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


def is_postgres() -> bool:
    return bool(database_url())


def adapt_script(script: str) -> str:
    """Turn the SQLite CREATE script into Postgres-compatible SQL."""
    if not is_postgres():
        return script
    return script.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY")


class PgCursor:
    """Thin cursor shim matching the sqlite3 API surface used by memory.py."""

    def __init__(self, cur, returning: bool = False):
        self._cur = cur
        self.lastrowid = None
        self.rowcount = cur.rowcount
        self._consumed = False
        if returning:
            row = cur.fetchone()
            self._consumed = True
            if row is not None:
                self.lastrowid = row.get("id") if isinstance(row, dict) else row[0]
                self.rowcount = 1

    def fetchone(self):
        if self._consumed:
            return None
        return self._cur.fetchone()

    def fetchall(self):
        if self._consumed:
            return []
        return self._cur.fetchall()


class PgConnection:
    """Connection shim over psycopg (autocommit, with one reconnect retry)."""

    def __init__(self, raw):
        self._raw = raw

    def _run(self, sql: str, params=()):
        import psycopg

        for attempt in range(2):
            try:
                cur = self._raw.cursor()
                cur.execute(sql, params)
                return cur
            except (psycopg.OperationalError, psycopg.InterfaceError):
                if attempt == 1:
                    raise
                # Neon suspends idle computes — reconnect once and retry.
                reset_pg_connection()
                self._raw = _pg_connect()

    def execute(self, sql: str, params=()):
        s = sql.strip()
        up = s.upper()
        returning = False
        if up.startswith("INSERT INTO") and "RETURNING" not in up and not up.startswith("INSERT INTO SETTINGS"):
            s = s.rstrip().rstrip(";") + " RETURNING id"
            returning = True
        cur = self._run(s.replace("?", "%s"), params)
        return PgCursor(cur, returning)

    def executescript(self, script: str):
        for stmt in script.split(";"):
            stmt = stmt.strip()
            if stmt:
                self._run(stmt, ())

    def commit(self):
        pass  # autocommit

    def close(self):
        pass  # shared connection stays open and is reused by the next call


def _pg_connect():
    global _pg_conn
    import psycopg
    from psycopg.rows import dict_row

    url = database_url()
    if not url:
        raise RuntimeError("DATABASE_URL مش متظبط")
    with _pg_lock:
        if _pg_conn is not None and not getattr(_pg_conn, "closed", True):
            return _pg_conn
        _pg_conn = psycopg.connect(url, autocommit=True, row_factory=dict_row, connect_timeout=15)
        return _pg_conn


def reset_pg_connection():
    global _pg_conn
    with _pg_lock:
        if _pg_conn is not None:
            try:
                _pg_conn.close()
            except Exception:
                pass
        _pg_conn = None


def connect():
    """Return a SQLite or Postgres connection depending on DATABASE_URL."""
    if is_postgres():
        return PgConnection(_pg_connect())
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn
