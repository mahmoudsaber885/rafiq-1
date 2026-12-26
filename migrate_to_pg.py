# -*- coding: utf-8 -*-
"""Copy the local SQLite database (rafiq.db) into Postgres / Neon.

Usage (PowerShell, from the rafiq folder):
  $env:DATABASE_URL = "postgresql://USER:PASS@HOST.neon.tech/neondb?sslmode=require"
  $env:RAFIQ_DB = "C:\\Users\\Algebaly\\rafiq\\rafiq.db"
  python migrate_to_pg.py

Safe to run more than once (it replaces each table's rows with the SQLite rows).
"""
from __future__ import annotations

import os
import sqlite3
import sys

SQLITE_PATH = os.environ.get("RAFIQ_DB", "rafiq.db")
if not os.environ.get("DATABASE_URL"):
    sys.exit("لازم تحدد DATABASE_URL (connection string بتاع Neon) الأول")

import db  # noqa: E402
import memory  # noqa: E402

# Child tables first when deleting (FK-safe), parent tables first when inserting.
DELETE_ORDER = [
    "journal", "habit_logs", "habits", "life_logs", "life_items", "people",
    "assessment_results", "moods", "facts", "messages", "settings", "guest_messages",
]
INSERT_ORDER = [
    "messages", "facts", "moods", "assessment_results", "people",
    "life_items", "life_logs", "habits", "habit_logs", "journal",
    "settings", "guest_messages",
]


def main() -> None:
    if not os.path.exists(SQLITE_PATH):
        sys.exit(f"مفيش ملف SQLite في: {SQLITE_PATH}")
    if not db.is_postgres():
        sys.exit("DATABASE_URL مش صالح")

    src = sqlite3.connect(SQLITE_PATH)
    src.row_factory = sqlite3.Row

    memory.init_db()  # creates the tables in Postgres if missing
    conn = memory._connect()
    for tbl in DELETE_ORDER:
        conn.execute(f"DELETE FROM {tbl}")
    total = 0
    for tbl in INSERT_ORDER:
        cols = [row[1] for row in src.execute(f"PRAGMA table_info({tbl})").fetchall()]
        rows = src.execute(f"SELECT * FROM {tbl}").fetchall()
        collist = ", ".join(cols)
        placeholders = ", ".join("?" for _ in cols)
        for r in rows:
            conn.execute(
                f"INSERT INTO {tbl} ({collist}) VALUES ({placeholders})",
                tuple(r[c] for c in cols),
            )
            total += 1
        if "id" in cols:
            # Keep Postgres sequences in sync so new inserts don't collide.
            conn.execute(
                f"SELECT setval(pg_get_serial_sequence('{tbl}', 'id'), "
                f"COALESCE((SELECT MAX(id) FROM {tbl}), 0) + 1, false)"
            )
        print(f"{tbl}: {len(rows)} rows")
    conn.commit()
    src.close()
    host = db.database_url().split("@")[-1].split("?")[0]
    print(f"تم ✅ — {total} صف اتنقلوا إلى {host}")


if __name__ == "__main__":
    main()
