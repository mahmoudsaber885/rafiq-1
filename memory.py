# -*- coding: utf-8 -*-
"""Storage for Rafiq: messages, facts (psychological memory), moods.

Runs on SQLite locally, or on PostgreSQL (Neon) when DATABASE_URL is set — see db.py.
"""
from __future__ import annotations

import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import db

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = db.DB_PATH

_lock = threading.RLock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect():
    return db.connect()


_initialized_key: tuple[str, str] | None = None


def init_db() -> None:
    global _initialized_key
    key = (str(DB_PATH), db.database_url())
    if _initialized_key == key:
        return
    if not db.is_postgres():
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        conn = _connect()
        try:
            conn.executescript(
                db.adapt_script(
                    """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS facts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fact TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'other',
                    source TEXT NOT NULL DEFAULT 'stated' CHECK (source IN ('stated', 'inferred')),
                    confidence REAL NOT NULL DEFAULT 0.7,
                    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'deleted')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_mentioned TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS moods (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    score INTEGER NOT NULL CHECK (score BETWEEN 1 AND 10),
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS assessment_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    assessment_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    score INTEGER NOT NULL,
                    max_score INTEGER NOT NULL,
                    level TEXT NOT NULL,
                    label TEXT NOT NULL,
                    flags TEXT NOT NULL DEFAULT '',
                    answers TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS people (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    relation TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'deleted')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS life_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL CHECK (kind IN ('annoy', 'joy')),
                    label TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'deleted')),
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS life_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    item_id INTEGER,
                    kind TEXT NOT NULL CHECK (kind IN ('annoy', 'joy')),
                    label TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS habits (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL CHECK (kind IN ('good', 'bad')),
                    plan TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'deleted')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS habit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    habit_id INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (habit_id) REFERENCES habits(id)
                );

                CREATE TABLE IF NOT EXISTS journal (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL CHECK (kind IN ('self', 'person')),
                    person_id INTEGER,
                    person_name TEXT NOT NULL DEFAULT '',
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS guest_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    sender_name TEXT NOT NULL,
                    person_id INTEGER,
                    recipient TEXT NOT NULL CHECK (recipient IN ('me', 'rafiq')),
                    content TEXT NOT NULL,
                    reply TEXT NOT NULL DEFAULT '',
                    is_read INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_messages_created ON messages(created_at);
                CREATE INDEX IF NOT EXISTS idx_moods_created ON moods(created_at);
                CREATE INDEX IF NOT EXISTS idx_assessments_created ON assessment_results(created_at);
                CREATE INDEX IF NOT EXISTS idx_life_logs_created ON life_logs(created_at);
                CREATE INDEX IF NOT EXISTS idx_habit_logs_created ON habit_logs(created_at);
                CREATE INDEX IF NOT EXISTS idx_journal_created ON journal(created_at);
                CREATE INDEX IF NOT EXISTS idx_guest_messages_created ON guest_messages(created_at);
                    """
                )
            )
            conn.commit()
        finally:
            conn.close()
    _initialized_key = key


# --------------------------------------------------------------------------
# Messages
# --------------------------------------------------------------------------
def add_message(role: str, content: str) -> int:
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO messages(role, content, created_at) VALUES (?, ?, ?)",
                (role, content, _now()),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def get_recent_messages(limit: int = 16) -> list[dict]:
    with _lock:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT role, content, created_at FROM messages ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]
        finally:
            conn.close()


def clear_messages() -> None:
    with _lock:
        conn = _connect()
        try:
            conn.execute("DELETE FROM messages")
            conn.commit()
        finally:
            conn.close()


# --------------------------------------------------------------------------
# Facts (psychological memory)
# --------------------------------------------------------------------------
def _normalize(text: str) -> str:
    return " ".join(text.strip().lower().split())


def add_fact(
    fact: str,
    category: str = "other",
    source: str = "stated",
    confidence: float = 0.7,
) -> int | None:
    """Insert a fact. If a near-identical fact exists, strengthen it instead."""
    fact = " ".join(fact.strip().split())
    if not fact:
        return None
    if category not in {
        "stressor",
        "trait",
        "coping",
        "goal",
        "relationship",
        "preference",
        "context",
        "other",
    }:
        category = "other"
    if source not in {"stated", "inferred"}:
        source = "inferred"
    confidence = max(0.0, min(1.0, float(confidence)))

    norm = _normalize(fact)
    now = _now()
    with _lock:
        conn = _connect()
        try:
            existing = conn.execute(
                "SELECT id, fact, confidence, source FROM facts WHERE status = 'active'"
            ).fetchall()
            for row in existing:
                if _normalize(row["fact"]) == norm:
                    new_conf = max(float(row["confidence"]), confidence)
                    new_source = (
                        "stated"
                        if source == "stated" or row["source"] == "stated"
                        else "inferred"
                    )
                    conn.execute(
                        "UPDATE facts SET confidence = ?, source = ?, updated_at = ?, last_mentioned = ? WHERE id = ?",
                        (new_conf, new_source, now, now, row["id"]),
                    )
                    conn.commit()
                    return int(row["id"])
            cur = conn.execute(
                """INSERT INTO facts(fact, category, source, confidence, status, created_at, updated_at, last_mentioned)
                   VALUES (?, ?, ?, ?, 'active', ?, ?, ?)""",
                (fact, category, source, confidence, now, now, now),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_facts(include_deleted: bool = False) -> list[dict]:
    with _lock:
        conn = _connect()
        try:
            if include_deleted:
                rows = conn.execute(
                    "SELECT * FROM facts ORDER BY confidence DESC, last_mentioned DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM facts WHERE status = 'active' ORDER BY confidence DESC, last_mentioned DESC"
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def delete_fact(fact_id: int) -> bool:
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE facts SET status = 'deleted', updated_at = ? WHERE id = ? AND status = 'active'",
                (_now(), fact_id),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def update_fact(fact_id: int, fact: str, category: str | None = None) -> bool:
    with _lock:
        conn = _connect()
        try:
            now = _now()
            if category:
                cur = conn.execute(
                    "UPDATE facts SET fact = ?, category = ?, source = 'stated', updated_at = ?, last_mentioned = ? WHERE id = ? AND status = 'active'",
                    (fact.strip(), category, now, now, fact_id),
                )
            else:
                cur = conn.execute(
                    "UPDATE facts SET fact = ?, source = 'stated', updated_at = ?, last_mentioned = ? WHERE id = ? AND status = 'active'",
                    (fact.strip(), now, now, fact_id),
                )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def build_profile_text(max_facts: int = 25) -> str:
    """Render active facts as a compact profile block for the system prompt."""
    facts = list_facts()[:max_facts]
    if not facts:
        return "لسه مفيش معلومات متسجلة عن المستخدم. اتعرف عليه من الكلام."
    lines = []
    for f in facts:
        tag = "مؤكد" if f["source"] == "stated" else "استنتاج"
        lines.append(f"- [{f['category']} | {tag} | ثقة {f['confidence']:.0%}] {f['fact']}")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Moods
# --------------------------------------------------------------------------
def add_mood(score: int, note: str = "") -> int:
    score = max(1, min(10, int(score)))
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO moods(score, note, created_at) VALUES (?, ?, ?)",
                (score, note.strip(), _now()),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_moods(limit: int = 30) -> list[dict]:
    with _lock:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM moods ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in reversed(rows)]
        finally:
            conn.close()


def mood_summary() -> str:
    moods = list_moods(14)
    if not moods:
        return ""
    avg = sum(m["score"] for m in moods) / len(moods)
    latest = moods[-1]
    return (
        f"آخر تسجيلات المزاج (من 10): متوسط {avg:.1f} على {len(moods)} تسجيل. "
        f"آخر تسجيل: {latest['score']}/10"
        + (f" — ملاحظة: {latest['note']}" if latest.get("note") else "")
    )


# --------------------------------------------------------------------------
# Assessment results (screening questionnaires)
# --------------------------------------------------------------------------
import json as _json


def add_assessment_result(result: dict, answers: list[int], extra: int | None = None) -> int:
    """Store a completed self-assessment result."""
    with _lock:
        conn = _connect()
        try:
            payload = {"answers": answers, "extra": extra}
            cur = conn.execute(
                """INSERT INTO assessment_results
                   (assessment_id, name, score, max_score, level, label, flags, answers, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    result["assessment_id"],
                    result["name"],
                    int(result["score"]),
                    int(result["max_score"]),
                    result["level"],
                    result["label"],
                    ",".join(result.get("flags", [])),
                    _json.dumps(payload, ensure_ascii=False),
                    _now(),
                ),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_assessment_results(limit: int = 30) -> list[dict]:
    with _lock:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT id, assessment_id, name, score, max_score, level, label, flags, created_at "
                "FROM assessment_results ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]
        finally:
            conn.close()


def assessment_summary() -> str:
    """Latest result per assessment type, for the chat system prompt."""
    rows = list_assessment_results(50)
    if not rows:
        return ""
    latest: dict[str, dict] = {}
    for r in rows:
        latest[r["assessment_id"]] = r
    lines = []
    for r in latest.values():
        lines.append(
            f"- {r['name']}: {r['score']}/{r['max_score']} — {r['label']} ({r['created_at'][:10]})"
        )
    lines.append("(دي نتائج اختبارات فرز ذاتية مبدئية، مش تشخيص طبي — استخدمها كخلفية بلطف ومتعاملش معاها كتشخيص نهائي)")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# People in the user's life
# --------------------------------------------------------------------------
def add_person(name: str, relation: str = "", notes: str = "") -> int:
    name = " ".join(name.strip().split())
    now = _now()
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO people(name, relation, notes, status, created_at, updated_at) VALUES (?, ?, ?, 'active', ?, ?)",
                (name, relation.strip(), notes.strip(), now, now),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_people() -> list[dict]:
    with _lock:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM people WHERE status = 'active' ORDER BY id ASC"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def get_person(person_id: int) -> dict | None:
    with _lock:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT * FROM people WHERE id = ? AND status = 'active'", (person_id,)
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()


def update_person(person_id: int, name: str | None = None, relation: str | None = None, notes: str | None = None) -> bool:
    with _lock:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT name, relation, notes FROM people WHERE id = ? AND status = 'active'",
                (person_id,),
            ).fetchone()
            if row is None:
                return False
            new_name = name.strip() if name is not None and name.strip() else row["name"]
            new_rel = relation.strip() if relation is not None else row["relation"]
            new_notes = notes.strip() if notes is not None else row["notes"]
            conn.execute(
                "UPDATE people SET name = ?, relation = ?, notes = ?, updated_at = ? WHERE id = ?",
                (new_name, new_rel, new_notes, _now(), person_id),
            )
            conn.commit()
            return True
        finally:
            conn.close()


def delete_person(person_id: int) -> bool:
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE people SET status = 'deleted', updated_at = ? WHERE id = ? AND status = 'active'",
                (_now(), person_id),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


# --------------------------------------------------------------------------
# Life items: things that annoy / things that make happy + occurrence logs
# --------------------------------------------------------------------------
LIFE_KINDS = ("annoy", "joy")


def add_life_item(kind: str, label: str) -> int | None:
    if kind not in LIFE_KINDS:
        return None
    label = " ".join(label.strip().split())
    if not label:
        return None
    norm = _normalize(label)
    with _lock:
        conn = _connect()
        try:
            existing = conn.execute(
                "SELECT id, label FROM life_items WHERE kind = ? AND status = 'active'", (kind,)
            ).fetchall()
            for row in existing:
                if _normalize(row["label"]) == norm:
                    return int(row["id"])
            cur = conn.execute(
                "INSERT INTO life_items(kind, label, status, created_at) VALUES (?, ?, 'active', ?)",
                (kind, label, _now()),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_life_items(kind: str | None = None) -> list[dict]:
    with _lock:
        conn = _connect()
        try:
            if kind in LIFE_KINDS:
                rows = conn.execute(
                    "SELECT * FROM life_items WHERE kind = ? AND status = 'active' ORDER BY id ASC",
                    (kind,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM life_items WHERE status = 'active' ORDER BY id ASC"
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def delete_life_item(item_id: int) -> bool:
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE life_items SET status = 'deleted' WHERE id = ? AND status = 'active'",
                (item_id,),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def log_life(kind: str, label: str = "", item_id: int | None = None, note: str = "") -> int | None:
    """Record that a life item happened now. Creates the item if label is new."""
    if kind not in LIFE_KINDS:
        return None
    label = " ".join(label.strip().split())
    with _lock:
        conn = _connect()
        try:
            if item_id is not None:
                row = conn.execute(
                    "SELECT label FROM life_items WHERE id = ? AND status = 'active'", (item_id,)
                ).fetchone()
                if row is None:
                    return None
                label = row["label"]
            elif not label:
                return None
            cur = conn.execute(
                "INSERT INTO life_logs(item_id, kind, label, note, created_at) VALUES (?, ?, ?, ?, ?)",
                (item_id, kind, label, note.strip(), _now()),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_life_logs(kind: str | None = None, limit: int = 30) -> list[dict]:
    with _lock:
        conn = _connect()
        try:
            if kind in LIFE_KINDS:
                rows = conn.execute(
                    "SELECT * FROM life_logs WHERE kind = ? ORDER BY id DESC LIMIT ?",
                    (kind, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM life_logs ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


# --------------------------------------------------------------------------
# Habits (good / bad) + daily logs
# --------------------------------------------------------------------------
HABIT_KINDS = ("good", "bad")


def add_habit(name: str, kind: str, plan: str = "") -> int | None:
    if kind not in HABIT_KINDS:
        return None
    name = " ".join(name.strip().split())
    if not name:
        return None
    now = _now()
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO habits(name, kind, plan, status, created_at, updated_at) VALUES (?, ?, ?, 'active', ?, ?)",
                (name, kind, plan.strip(), now, now),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_habits() -> list[dict]:
    with _lock:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM habits WHERE status = 'active' ORDER BY kind ASC, id ASC"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def get_habit(habit_id: int) -> dict | None:
    with _lock:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT * FROM habits WHERE id = ? AND status = 'active'", (habit_id,)
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()


def update_habit(habit_id: int, name: str | None = None, plan: str | None = None) -> bool:
    with _lock:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT name, plan FROM habits WHERE id = ? AND status = 'active'", (habit_id,)
            ).fetchone()
            if row is None:
                return False
            new_name = name.strip() if name is not None and name.strip() else row["name"]
            new_plan = plan.strip() if plan is not None else row["plan"]
            conn.execute(
                "UPDATE habits SET name = ?, plan = ?, updated_at = ? WHERE id = ?",
                (new_name, new_plan, _now(), habit_id),
            )
            conn.commit()
            return True
        finally:
            conn.close()


def delete_habit(habit_id: int) -> bool:
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE habits SET status = 'deleted', updated_at = ? WHERE id = ? AND status = 'active'",
                (_now(), habit_id),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def log_habit(habit_id: int, status: str, note: str = "") -> int | None:
    with _lock:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT kind FROM habits WHERE id = ? AND status = 'active'", (habit_id,)
            ).fetchone()
            if row is None:
                return None
            allowed = {"done", "skip"} if row["kind"] == "good" else {"slip", "resist"}
            if status not in allowed:
                return None
            cur = conn.execute(
                "INSERT INTO habit_logs(habit_id, status, note, created_at) VALUES (?, ?, ?, ?)",
                (habit_id, status, note.strip(), _now()),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_habit_logs(habit_id: int | None = None, limit: int = 30) -> list[dict]:
    with _lock:
        conn = _connect()
        try:
            if habit_id is not None:
                rows = conn.execute(
                    "SELECT * FROM habit_logs WHERE habit_id = ? ORDER BY id DESC LIMIT ?",
                    (habit_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM habit_logs ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def habit_today_status() -> dict[int, str]:
    """Latest log status per habit for today (UTC date)."""
    today = _now()[:10]
    out: dict[int, str] = {}
    with _lock:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT habit_id, status FROM habit_logs WHERE created_at LIKE ? ORDER BY id ASC",
                (today + "%",),
            ).fetchall()
            for r in rows:
                out[int(r["habit_id"])] = r["status"]
            return out
        finally:
            conn.close()


def habit_week_count() -> dict[int, int]:
    """Count of helpful logs (done for good habits, resist for bad) in last 7 days."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
    with _lock:
        conn = _connect()
        try:
            rows = conn.execute(
                """SELECT h.id AS habit_id, h.kind AS kind, COUNT(l.id) AS cnt
                   FROM habits h LEFT JOIN habit_logs l
                     ON l.habit_id = h.id
                    AND l.created_at >= ?
                    AND ((h.kind = 'good' AND l.status = 'done') OR (h.kind = 'bad' AND l.status = 'resist'))
                   WHERE h.status = 'active'
                   GROUP BY h.id""",
                (cutoff,),
            ).fetchall()
            return {int(r["habit_id"]): int(r["cnt"]) for r in rows}
        finally:
            conn.close()


# --------------------------------------------------------------------------
# Journal (daily note to self / to a person)
# --------------------------------------------------------------------------
def add_journal(kind: str, content: str, person_id: int | None = None, person_name: str = "") -> int | None:
    if kind not in ("self", "person"):
        return None
    content = content.strip()
    if not content:
        return None
    if kind == "person" and person_id is not None:
        p = get_person(person_id)
        if p is None:
            return None
        person_name = p["name"]
    if kind == "self":
        person_id = None
        person_name = ""
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO journal(kind, person_id, person_name, content, created_at) VALUES (?, ?, ?, ?, ?)",
                (kind, person_id, person_name.strip(), content, _now()),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_journal(limit: int = 50) -> list[dict]:
    with _lock:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM journal ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def delete_journal(journal_id: int) -> bool:
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM journal WHERE id = ?", (journal_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


# --------------------------------------------------------------------------
# Summaries for the chat system prompt
# --------------------------------------------------------------------------
def people_summary() -> str:
    people = list_people()
    if not people:
        return ""
    lines = []
    for p in people:
        extra = f" — {p['notes']}" if p.get("notes") else ""
        rel = f" ({p['relation']})" if p.get("relation") else ""
        lines.append(f"- {p['name']}{rel}{extra}")
    return "\n".join(lines)


def life_summary() -> str:
    annoy_items = [i["label"] for i in list_life_items("annoy")]
    joy_items = [i["label"] for i in list_life_items("joy")]
    logs = list_life_logs(limit=6)
    parts = []
    if annoy_items:
        parts.append("حاجات بتضايق المستخدم: " + "، ".join(annoy_items))
    if joy_items:
        parts.append("حاجات بتفرّح المستخدم: " + "، ".join(joy_items))
    if logs:
        recent = "؛ ".join(f"{'ضايق' if l['kind']=='annoy' else 'فرّح'}: {l['label']}" for l in reversed(logs))
        parts.append("آخر سجل: " + recent)
    return "\n".join(parts)


def habits_summary() -> str:
    habits = list_habits()
    if not habits:
        return ""
    today = habit_today_status()
    lines = []
    for h in habits:
        label = "عادة حلوة" if h["kind"] == "good" else "عادة وحشة"
        st = today.get(h["id"])
        st_txt = f" — النهارده: {st}" if st else ""
        plan_txt = f" — الخطة: {h['plan']}" if h.get("plan") else ""
        lines.append(f"- [{label}] {h['name']}{st_txt}{plan_txt}")
    return "\n".join(lines)


def journal_summary() -> str:
    entries = list_journal(3)
    if not entries:
        return ""
    lines = []
    for e in entries:
        who = "لنفسه" if e["kind"] == "self" else f"لـ{e['person_name']}"
        snippet = e["content"].replace("\n", " ")[:160]
        lines.append(f"- ({e['created_at'][:10]}) {who}: {snippet}")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Settings (key/value, e.g. LLM provider config)
# --------------------------------------------------------------------------
def get_setting(key: str, default: str | None = None) -> str | None:
    with _lock:
        conn = _connect()
        try:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default
        finally:
            conn.close()


def set_setting(key: str, value: str) -> None:
    with _lock:
        conn = _connect()
        try:
            conn.execute(
                """
                INSERT INTO settings(key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, _now()),
            )
            conn.commit()
        finally:
            conn.close()


def delete_setting(key: str) -> None:
    with _lock:
        conn = _connect()
        try:
            conn.execute("DELETE FROM settings WHERE key = ?", (key,))
            conn.commit()
        finally:
            conn.close()


# --------------------------------------------------------------------------
# Guest messages — notes left by other people (brother, friend...) in the app
# --------------------------------------------------------------------------
def add_guest_message(
    sender_name: str,
    content: str,
    recipient: str = "me",
    person_id: int | None = None,
) -> int | None:
    sender_name = " ".join((sender_name or "").split())[:80]
    content = (content or "").strip()
    if not sender_name or not content or recipient not in ("me", "rafiq"):
        return None
    content = content[:4000]
    if person_id is not None and get_person(person_id) is None:
        person_id = None
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO guest_messages(sender_name, person_id, recipient, content, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (sender_name, person_id, recipient, content, _now()),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def list_guest_messages(limit: int = 50) -> list[dict]:
    with _lock:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT * FROM guest_messages ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()


def set_guest_message_reply(msg_id: int, reply: str) -> bool:
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE guest_messages SET reply = ? WHERE id = ?", ((reply or "").strip()[:4000], msg_id)
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def mark_guest_message_read(msg_id: int, read: bool = True) -> bool:
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE guest_messages SET is_read = ? WHERE id = ?", (1 if read else 0, msg_id)
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def delete_guest_message(msg_id: int) -> bool:
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM guest_messages WHERE id = ?", (msg_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def guest_messages_summary(limit: int = 5) -> str:
    rows = list_guest_messages(limit)
    if not rows:
        return ""
    lines = []
    for m in reversed(rows):
        dest = "للمستخدم" if m["recipient"] == "me" else "لرفيق"
        snippet = (m["content"] or "").replace("\n", " ")[:200]
        reply = (m.get("reply") or "").replace("\n", " ")[:160]
        line = f"- من {m['sender_name']} ({m['created_at'][:10]}) {dest}: {snippet}"
        if reply:
            line += f" | رد رفيق: {reply}"
        lines.append(line)
    return "\n".join(lines)
