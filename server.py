# -*- coding: utf-8 -*-
"""Rafiq — FastAPI backend: chat with Egyptian personality, memory, mood, safety."""
from __future__ import annotations

import asyncio
import hmac
import os
import time
from pathlib import Path
from typing import Literal

# Optional local settings file for hosting (created on the server, never shipped).
try:
    import deploy_env  # type: ignore

    deploy_env.apply()
except Exception:
    pass

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import assessments
import auth
import db
import guides
import llm
import memory
import prompts
import report
import safety

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(title="رفيق", version="0.1.0")

# ---------------------------------------------------------------------------
# Access control (only active when RAFIQ_ACCESS_PASSWORD is set — hosting)
# ---------------------------------------------------------------------------
def _is_https(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    return request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower() == "https"


@app.middleware("http")
async def _auth_gate(request: Request, call_next):
    if not auth.auth_enabled():
        return await call_next(request)
    path = request.url.path
    public = (
        path in ("/login", "/api/login", "/healthz", "/guest", "/api/auth/status")
        or path.startswith("/api/guest/")
        or path.startswith("/api/cron/")
    )
    if public or auth.verify_session(request.cookies.get(auth.COOKIE_OWNER), "owner"):
        return await call_next(request)
    if path.startswith("/api/"):
        return JSONResponse({"detail": "محتاج تسجيل دخول"}, status_code=401)
    return RedirectResponse("/login", status_code=302)


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class MoodRequest(BaseModel):
    score: int = Field(ge=1, le=10)
    note: str = Field(default="", max_length=500)


class FactCreate(BaseModel):
    fact: str = Field(min_length=1, max_length=300)
    category: str = "other"


class FactUpdate(BaseModel):
    fact: str = Field(min_length=1, max_length=300)
    category: str | None = None


class AssessmentSubmit(BaseModel):
    answers: list[int] = Field(min_length=1, max_length=50)
    extra: int | None = Field(default=None, ge=0, le=3)


class WarningSignsSubmit(BaseModel):
    signs: list[str] = Field(default_factory=list)


# --- People / life / habits / journal ---
class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    relation: str = Field(default="", max_length=100)
    notes: str = Field(default="", max_length=1000)


class PersonUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=100)
    relation: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=1000)


class LifeItemIn(BaseModel):
    kind: Literal["annoy", "joy"]
    label: str = Field(min_length=1, max_length=120)


class LifeLogIn(BaseModel):
    kind: Literal["annoy", "joy"]
    item_id: int | None = None
    label: str = Field(default="", max_length=120)
    note: str = Field(default="", max_length=300)


class HabitIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["good", "bad"]
    plan: str = Field(default="", max_length=600)


class HabitUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    plan: str | None = Field(default=None, max_length=600)


class HabitLogIn(BaseModel):
    status: Literal["done", "skip", "slip", "resist"]
    note: str = Field(default="", max_length=300)


class JournalIn(BaseModel):
    kind: Literal["self", "person"]
    content: str = Field(min_length=1, max_length=4000)
    person_id: int | None = None


class GuestMessageIn(BaseModel):
    sender_name: str = Field(min_length=1, max_length=80)
    content: str = Field(min_length=1, max_length=4000)
    recipient: Literal["me", "rafiq"] = "me"
    person_id: int | None = None


class GuestPublicMessageIn(BaseModel):
    sender_name: str = Field(min_length=1, max_length=80)
    content: str = Field(min_length=1, max_length=4000)
    recipient: Literal["me", "rafiq"] = "me"


class LoginIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)


# --- LLM settings (provider / model switching) ---
class LLMSettingsIn(BaseModel):
    provider: Literal["ollama", "api"] = "ollama"
    ollama_url: str = Field(default="http://127.0.0.1:11434", max_length=300)
    ollama_model: str = Field(default="qwen3.5", max_length=120)
    num_gpu: int = Field(default=0, ge=0, le=8)
    api_preset: str = Field(default="custom", max_length=40)
    api_base: str = Field(default="", max_length=300)
    api_key: str = Field(default="", max_length=500)  # empty = keep saved key
    api_model: str = Field(default="", max_length=120)
    timeout: int = Field(default=180, ge=10, le=600)


class LLMOverridesIn(BaseModel):
    provider: Literal["ollama", "api"] | None = None
    ollama_url: str | None = Field(default=None, max_length=300)
    ollama_model: str | None = Field(default=None, max_length=120)
    num_gpu: int | None = Field(default=None, ge=0, le=8)
    api_preset: str | None = Field(default=None, max_length=40)
    api_base: str | None = Field(default=None, max_length=300)
    api_key: str | None = Field(default=None, max_length=500)
    api_model: str | None = Field(default=None, max_length=120)
    timeout: int | None = Field(default=None, ge=10, le=600)


# --- State report (email / Telegram / ntfy / webhook) ---
class ReportEmailIn(BaseModel):
    smtp_host: str = Field(default="smtp.gmail.com", max_length=200)
    smtp_port: int = Field(default=465, ge=1, le=65535)
    username: str = Field(default="", max_length=200)
    password: str = Field(default="", max_length=300)  # empty = keep saved
    from_addr: str = Field(default="", max_length=200)
    to_addr: str = Field(default="", max_length=200)


class ReportTelegramIn(BaseModel):
    bot_token: str = Field(default="", max_length=300)  # empty = keep saved
    chat_id: str = Field(default="", max_length=100)


class ReportNtfyIn(BaseModel):
    server: str = Field(default="https://ntfy.sh", max_length=300)
    topic: str = Field(default="", max_length=100)


class ReportResendIn(BaseModel):
    api_key: str = Field(default="", max_length=300)  # empty = keep saved
    from_addr: str = Field(default="onboarding@resend.dev", max_length=200)
    to_addr: str = Field(default="", max_length=200)


class ReportWebhookIn(BaseModel):
    url: str = Field(default="", max_length=500)


class ReportConfigIn(BaseModel):
    enabled: bool = False
    frequency: Literal["daily", "weekly"] = "daily"
    time: str = Field(default="20:00", max_length=5)
    weekday: int = Field(default=5, ge=0, le=6)
    days: int = Field(default=7, ge=1, le=30)
    channels: list[Literal["email", "resend", "telegram", "ntfy", "webhook"]] = Field(default_factory=list)
    email: ReportEmailIn = Field(default_factory=ReportEmailIn)
    resend: ReportResendIn = Field(default_factory=ReportResendIn)
    telegram: ReportTelegramIn = Field(default_factory=ReportTelegramIn)
    ntfy: ReportNtfyIn = Field(default_factory=ReportNtfyIn)
    webhook: ReportWebhookIn = Field(default_factory=ReportWebhookIn)


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------
@app.on_event("startup")
async def _startup() -> None:
    memory.init_db()
    global _report_task
    try:
        _report_task = asyncio.create_task(_report_scheduler())
    except Exception:
        pass


_report_task: asyncio.Task | None = None


async def _report_scheduler() -> None:
    """Check every 30s whether the scheduled state report is due."""
    while True:
        await asyncio.sleep(30)
        try:
            await asyncio.to_thread(report.maybe_send_scheduled)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def build_system_prompt(risk: str) -> str:
    parts = [prompts.RAFIQ_SYSTEM_PROMPT]

    profile = memory.build_profile_text()
    parts.append(f"## الملف الشخصي (من محادثات سابقة)\n{profile}")

    mood = memory.mood_summary()
    if mood:
        parts.append(f"## المزاج\n{mood}")

    assessment = memory.assessment_summary()
    if assessment:
        parts.append(f"## نتائج التقييمات المبدئية\n{assessment}")

    people = memory.people_summary()
    if people:
        parts.append(f"## أشخاص مهمين في حياة المستخدم\n{people}")

    life = memory.life_summary()
    if life:
        parts.append(f"## حاجات بتضايق المستخدم / بتفرّحه (من سجل التطبيق)\n{life}")

    habits = memory.habits_summary()
    if habits:
        parts.append(f"## عادات المستخدم\n{habits}")

    journal = memory.journal_summary()
    if journal:
        parts.append(f"## آخر رسايل اليومية\n{journal}")

    guest = memory.guest_messages_summary()
    if guest:
        parts.append(f"## رسائل من ناس تانيين سابوها في الأبلكيشن\n{guest}")

    if risk == "high":
        parts.append(prompts.CRISIS_ADDENDUM)

    return "\n\n".join(parts)


def build_messages(history: list[dict], user_text: str, risk: str) -> list[dict]:
    messages = [{"role": "system", "content": build_system_prompt(risk)}]
    for m in history:
        if m["role"] in ("user", "assistant"):
            messages.append({"role": m["role"], "content": m["content"]})
    messages.append({"role": "user", "content": user_text})
    return messages


def _extract_and_store(user_text: str) -> list[dict]:
    """Run fact extraction in a worker thread; never raises."""
    try:
        facts = llm.extract_facts(user_text, prompts.FACT_EXTRACTION_PROMPT)
    except Exception:
        return []
    stored = []
    for f in facts:
        try:
            fid = memory.add_fact(
                f["fact"],
                category=f.get("category", "other"),
                source=f.get("source", "inferred"),
                confidence=f.get("confidence", 0.7),
            )
            if fid:
                stored.append(f)
        except Exception:
            continue
    return stored


# ---------------------------------------------------------------------------
# API routes
# ---------------------------------------------------------------------------
@app.get("/api/health")
def health() -> dict:
    cfg = llm.get_config()
    return {
        "status": "ok",
        "llm_available": llm.is_available(cfg),
        "provider": cfg["provider"],
        "provider_label": llm.provider_label(cfg),
        "model": cfg["ollama_model"] if cfg["provider"] == "ollama" else cfg["api_model"],
        "api_preset": cfg["api_preset"],
    }


# ---------------------------------------------------------------------------
# LLM settings — switch between local Ollama and a cloud API (e.g. Gemini)
# ---------------------------------------------------------------------------
@app.get("/api/settings/llm")
def get_llm_settings() -> dict:
    cfg = llm.get_config()
    return {
        "config": llm.public_config(cfg),
        "presets": llm.presets_public(),
        "privacy_note": llm.PRIVACY_NOTE,
        "llm_available": llm.is_available(cfg),
    }


@app.put("/api/settings/llm")
def update_llm_settings(req: LLMSettingsIn) -> dict:
    public = llm.save_config(req.model_dump())
    return {"config": public, "llm_available": llm.is_available()}


@app.post("/api/settings/llm/test")
def test_llm_settings(req: LLMOverridesIn) -> dict:
    """Test the form values (without saving) and report latency."""
    return llm.test_connection(req.model_dump())


@app.get("/api/settings/ollama/models")
def get_ollama_models(url: str | None = None) -> dict:
    try:
        models = llm.list_ollama_models(url)
    except llm.LLMError as e:
        raise HTTPException(status_code=503, detail=str(e))
    return {"models": models, "ollama_url": (url or llm.get_config()["ollama_url"])}


@app.post("/api/settings/llm/api-models")
def get_api_models(req: LLMOverridesIn) -> dict:
    try:
        return {"models": llm.list_api_models(req.model_dump())}
    except llm.LLMError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ---------------------------------------------------------------------------
# State report — periodic summary delivered by email / Telegram / ntfy / webhook
# ---------------------------------------------------------------------------
@app.get("/api/report/settings")
def get_report_settings() -> dict:
    return {
        "config": report.public_config(),
        "state": report.get_state(),
        "help": report.HELP,
        "weekdays": report.WEEKDAYS,
    }


@app.put("/api/report/settings")
def update_report_settings(req: ReportConfigIn) -> dict:
    public = report.save_config(req.model_dump())
    return {"config": public, "state": report.get_state()}


@app.get("/api/report/preview")
def preview_report(days: int = 7) -> dict:
    rep = report.build_report(days)
    return {"title": rep["title"], "text": rep["text"], "html": rep["html"]}


@app.post("/api/report/send")
async def send_report_now() -> dict:
    try:
        res = await asyncio.to_thread(report.send_report)
    except report.ReportError as e:
        raise HTTPException(status_code=400, detail=str(e))
    res["state"] = report.get_state()
    return res


@app.get("/api/chat/history")
def chat_history(limit: int = 50) -> dict:
    return {"messages": memory.get_recent_messages(limit=max(1, min(limit, 200)))}


@app.post("/api/chat")
async def chat(req: ChatRequest) -> dict:
    user_text = req.message.strip()
    if not user_text:
        raise HTTPException(status_code=400, detail="الرسالة فاضية")

    risk = safety.detect_risk(user_text)

    # Read history BEFORE persisting the new message, so the user message is
    # not sent to the model twice.
    history = memory.get_recent_messages(limit=16)
    memory.add_message("user", user_text)

    messages = build_messages(history, user_text, risk)
    try:
        reply = await asyncio.to_thread(llm.chat, messages)
    except llm.LLMError as e:
        raise HTTPException(status_code=503, detail=str(e))

    if not reply:
        reply = "معلش، محصلش رد من الموديل دلوقتي. جرب تاني بعد شوية."

    memory.add_message("assistant", reply)

    # Extract memory facts in the background so the chat reply is not delayed.
    # Local CPU models can take ~60s per extraction, so we fire-and-forget.
    try:
        asyncio.get_running_loop().run_in_executor(None, _extract_and_store, user_text)
    except Exception:
        pass

    return {
        "reply": reply,
        "risk": risk,
        "resources": safety.HELP_RESOURCES.get(risk, []) if risk != "none" else [],
    }


@app.post("/api/chat/reset")
def chat_reset() -> dict:
    memory.clear_messages()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Moods
# ---------------------------------------------------------------------------
@app.post("/api/mood")
def add_mood(req: MoodRequest) -> dict:
    mid = memory.add_mood(req.score, req.note)
    return {"id": mid, "moods": memory.list_moods(30)}


@app.get("/api/mood")
def get_moods() -> dict:
    return {"moods": memory.list_moods(30)}


# ---------------------------------------------------------------------------
# Memory (facts)
# ---------------------------------------------------------------------------
@app.get("/api/facts")
def get_facts() -> dict:
    return {"facts": memory.list_facts()}


@app.post("/api/facts")
def create_fact(req: FactCreate) -> dict:
    fid = memory.add_fact(req.fact, category=req.category, source="stated", confidence=1.0)
    if fid is None:
        raise HTTPException(status_code=400, detail="معلومة غير صالحة")
    return {"id": fid, "facts": memory.list_facts()}


@app.put("/api/facts/{fact_id}")
def edit_fact(fact_id: int, req: FactUpdate) -> dict:
    if not memory.update_fact(fact_id, req.fact, req.category):
        raise HTTPException(status_code=404, detail="المعلومة مش موجودة")
    return {"facts": memory.list_facts()}


@app.delete("/api/facts/{fact_id}")
def remove_fact(fact_id: int) -> dict:
    if not memory.delete_fact(fact_id):
        raise HTTPException(status_code=404, detail="المعلومة مش موجودة")
    return {"facts": memory.list_facts()}


# ---------------------------------------------------------------------------
# Assessments (screening questionnaires)
# ---------------------------------------------------------------------------
@app.get("/api/assessments")
def list_assessments() -> dict:
    return {
        "assessments": assessments.catalog(),
        "disclaimer": assessments.DISCLAIMER,
        "results": memory.list_assessment_results(20),
    }


@app.get("/api/assessments/results")
def get_assessment_results(limit: int = 30) -> dict:
    return {"results": memory.list_assessment_results(max(1, min(limit, 100)))}


@app.get("/api/assessments/{assessment_id}")
def get_assessment(assessment_id: str) -> dict:
    data = assessments.public_assessment(assessment_id)
    if data is None:
        raise HTTPException(status_code=404, detail="الاختبار مش موجود")
    return data


@app.post("/api/assessments/{assessment_id}/submit")
def submit_assessment(assessment_id: str, req: AssessmentSubmit) -> dict:
    try:
        result = assessments.compute_result(assessment_id, req.answers, extra=req.extra)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    rid = memory.add_assessment_result(result, req.answers, req.extra)
    resources = safety.HELP_RESOURCES["high"] if "self_harm_risk" in result["flags"] else []
    return {"id": rid, "result": result, "resources": resources}


@app.post("/api/assessments/warning-signs")
def submit_warning_signs(req: WarningSignsSubmit) -> dict:
    signs = [s for s in req.signs if isinstance(s, str)][:20]
    if not signs:
        return {
            "has_signs": False,
            "message": "مفيش علامات مختارة. لو حاسس بأي حاجة تانية مش في القائمة، تقدر تحكي لرفيق عنها.",
        }
    return {
        "has_signs": True,
        "message": assessments.WARNING_SIGNS["note"],
        "resources": safety.HELP_RESOURCES["medium"],
    }


# ---------------------------------------------------------------------------
# People in the user's life
# ---------------------------------------------------------------------------
@app.get("/api/people")
def get_people() -> dict:
    return {"people": memory.list_people()}


@app.post("/api/people")
def create_person(req: PersonIn) -> dict:
    pid = memory.add_person(req.name, req.relation, req.notes)
    return {"id": pid, "people": memory.list_people()}


@app.put("/api/people/{person_id}")
def edit_person(person_id: int, req: PersonUpdate) -> dict:
    if not memory.update_person(person_id, name=req.name, relation=req.relation, notes=req.notes):
        raise HTTPException(status_code=404, detail="الشخص مش موجود")
    return {"people": memory.list_people()}


@app.delete("/api/people/{person_id}")
def remove_person(person_id: int) -> dict:
    if not memory.delete_person(person_id):
        raise HTTPException(status_code=404, detail="الشخص مش موجود")
    return {"people": memory.list_people()}


# ---------------------------------------------------------------------------
# Life items: things that annoy / make happy + quick logs
# ---------------------------------------------------------------------------
@app.get("/api/life")
def get_life() -> dict:
    return {
        "items": memory.list_life_items(),
        "logs": memory.list_life_logs(limit=30),
    }


@app.post("/api/life/items")
def create_life_item(req: LifeItemIn) -> dict:
    iid = memory.add_life_item(req.kind, req.label)
    if iid is None:
        raise HTTPException(status_code=400, detail="العنصر غير صالح")
    return {"id": iid, "items": memory.list_life_items()}


@app.delete("/api/life/items/{item_id}")
def remove_life_item(item_id: int) -> dict:
    if not memory.delete_life_item(item_id):
        raise HTTPException(status_code=404, detail="العنصر مش موجود")
    return {"items": memory.list_life_items()}


@app.post("/api/life/logs")
def create_life_log(req: LifeLogIn) -> dict:
    if req.item_id is None:
        label = req.label.strip()
        if not label:
            raise HTTPException(status_code=400, detail="اكتب أو اختار حاجة")
        iid = memory.add_life_item(req.kind, label)
        if iid is None:
            raise HTTPException(status_code=400, detail="العنصر غير صالح")
        lid = memory.log_life(req.kind, item_id=iid, note=req.note)
    else:
        lid = memory.log_life(req.kind, item_id=req.item_id, note=req.note)
    if lid is None:
        raise HTTPException(status_code=404, detail="العنصر مش موجود")
    return {
        "id": lid,
        "items": memory.list_life_items(),
        "logs": memory.list_life_logs(limit=30),
    }


# ---------------------------------------------------------------------------
# Habits (good / bad) + daily logs + guide
# ---------------------------------------------------------------------------
def _habits_payload() -> dict:
    today = memory.habit_today_status()
    week = memory.habit_week_count()
    out = []
    for h in memory.list_habits():
        h = dict(h)
        h["today_status"] = today.get(h["id"])
        h["week_count"] = week.get(h["id"], 0)
        out.append(h)
    return {
        "habits": out,
        "guide": guides.HABIT_GUIDE,
        "allen_carr": guides.ALLEN_CARR_GUIDE,
    }


@app.get("/api/habits")
def get_habits() -> dict:
    return _habits_payload()


@app.post("/api/habits")
def create_habit(req: HabitIn) -> dict:
    hid = memory.add_habit(req.name, req.kind, req.plan)
    if hid is None:
        raise HTTPException(status_code=400, detail="العادة غير صالحة")
    data = _habits_payload()
    data["id"] = hid
    return data


@app.put("/api/habits/{habit_id}")
def edit_habit(habit_id: int, req: HabitUpdate) -> dict:
    if not memory.update_habit(habit_id, name=req.name, plan=req.plan):
        raise HTTPException(status_code=404, detail="العادة مش موجودة")
    return _habits_payload()


@app.delete("/api/habits/{habit_id}")
def remove_habit(habit_id: int) -> dict:
    if not memory.delete_habit(habit_id):
        raise HTTPException(status_code=404, detail="العادة مش موجودة")
    return _habits_payload()


@app.post("/api/habits/{habit_id}/log")
def log_habit(habit_id: int, req: HabitLogIn) -> dict:
    lid = memory.log_habit(habit_id, req.status, req.note)
    if lid is None:
        raise HTTPException(status_code=400, detail="حالة غير مناسبة للعادة دي")
    data = _habits_payload()
    data["log_id"] = lid
    return data


@app.get("/api/habits/{habit_id}/logs")
def get_habit_logs(habit_id: int, limit: int = 20) -> dict:
    return {"logs": memory.list_habit_logs(habit_id, limit=max(1, min(limit, 100)))}


# ---------------------------------------------------------------------------
# Journal (daily note to self / to a person)
# ---------------------------------------------------------------------------
@app.get("/api/journal")
def get_journal(limit: int = 50) -> dict:
    return {"entries": memory.list_journal(limit=max(1, min(limit, 200)))}


@app.post("/api/journal")
def create_journal(req: JournalIn) -> dict:
    if req.kind == "person" and req.person_id is None:
        raise HTTPException(status_code=400, detail="اختار الشخص")
    jid = memory.add_journal(req.kind, req.content, person_id=req.person_id)
    if jid is None:
        raise HTTPException(status_code=400, detail="الرسالة فاضية أو الشخص مش موجود")
    return {"id": jid, "entries": memory.list_journal(limit=50)}


@app.delete("/api/journal/{journal_id}")
def remove_journal(journal_id: int) -> dict:
    if not memory.delete_journal(journal_id):
        raise HTTPException(status_code=404, detail="الرسالة مش موجودة")
    return {"entries": memory.list_journal(limit=50)}


# ---------------------------------------------------------------------------
# Guest messages — notes left in the app by other people (brother, friend...)
# ---------------------------------------------------------------------------
@app.get("/api/messages")
def get_messages(limit: int = 50) -> dict:
    msgs = memory.list_guest_messages(max(1, min(limit, 200)))
    return {"messages": msgs, "unread": sum(1 for m in msgs if not m["is_read"])}


async def _store_guest_message(sender: str, content: str, recipient: str, person_id: int | None) -> dict:
    if not sender or not content:
        raise HTTPException(status_code=400, detail="اكتب اسمك والرسالة")
    mid = memory.add_guest_message(sender, content, recipient, person_id)
    if mid is None:
        raise HTTPException(status_code=400, detail="الرسالة غير صالحة")

    reply = ""
    reply_error = ""
    if recipient == "rafiq":
        risk = safety.detect_risk(content)
        system = (
            prompts.RAFIQ_SYSTEM_PROMPT
            + f"\n\n## ملاحظة\nاللي بيكلمك دلوقتي شخص تاني (اسمه {sender}) بيسيب رسالة جوه "
            "أبلكيشن المستخدم — مش صاحب الحساب. رد عليه بالعامية المصرية بشكل قصير ودافي، "
            "ومتسألوش أسئلة عن صاحب الحساب ولا تفشي أي حاجة من ملفه الشخصي."
        )
        if risk == "high":
            system += "\n\n" + prompts.CRISIS_ADDENDUM
        try:
            reply = await asyncio.to_thread(
                llm.chat,
                [
                    {"role": "system", "content": system},
                    {"role": "user", "content": content},
                ],
            )
        except llm.LLMError as e:
            reply_error = str(e)
        if reply:
            memory.set_guest_message_reply(mid, reply)

    out = {"id": mid, "reply": reply}
    if reply_error:
        out["reply_error"] = reply_error
    return out


@app.post("/api/messages")
async def create_message(req: GuestMessageIn) -> dict:
    out = await _store_guest_message(req.sender_name.strip(), req.content.strip(), req.recipient, req.person_id)
    out["messages"] = memory.list_guest_messages(50)
    return out


@app.post("/api/messages/{msg_id}/read")
def read_message(msg_id: int) -> dict:
    if not memory.mark_guest_message_read(msg_id, True):
        raise HTTPException(status_code=404, detail="الرسالة مش موجودة")
    msgs = memory.list_guest_messages(50)
    return {"messages": msgs, "unread": sum(1 for m in msgs if not m["is_read"])}


@app.delete("/api/messages/{msg_id}")
def remove_message(msg_id: int) -> dict:
    if not memory.delete_guest_message(msg_id):
        raise HTTPException(status_code=404, detail="الرسالة مش موجودة")
    msgs = memory.list_guest_messages(50)
    return {"messages": msgs, "unread": sum(1 for m in msgs if not m["is_read"])}


# ---------------------------------------------------------------------------
# Access / login / guest link (for hosting outside the laptop)
# ---------------------------------------------------------------------------
@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "db": "postgres" if db.is_postgres() else "sqlite"}


@app.api_route("/api/cron/report", methods=["GET", "POST"])
async def cron_report(request: Request, token: str = "") -> dict:
    """Called by an external cron (e.g. cron-job.org) to send the due report.

    Protected by RAFIQ_CRON_TOKEN (query param `?token=` or header `X-Cron-Token`);
    works even if the hosting instance was asleep — the request wakes it up.
    """
    expected = os.environ.get("RAFIQ_CRON_TOKEN", "")
    supplied = token or request.headers.get("x-cron-token", "")
    if not expected or not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=403, detail="توكن غير صالح")
    try:
        res = await asyncio.to_thread(report.maybe_send_scheduled)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(e))
    return {"ok": True, "sent": bool(res and res.get("ok")), "result": res}


@app.get("/api/auth/status")
def auth_status() -> dict:
    return {"auth_enabled": auth.auth_enabled(), "guest_enabled": auth.guest_enabled()}


@app.get("/login")
def login_page():
    if not auth.auth_enabled():
        return RedirectResponse("/", status_code=302)
    return FileResponse(str(BASE_DIR / "login.html"))


@app.post("/api/login")
def login(req: LoginIn, request: Request):
    if not auth.auth_enabled():
        return {"ok": True}
    if not auth.check_password(req.password):
        time.sleep(0.6)
        raise HTTPException(status_code=401, detail="الباسورد غلط")
    resp = JSONResponse({"ok": True})
    resp.set_cookie(
        auth.COOKIE_OWNER,
        auth.make_session("owner"),
        max_age=auth.SESSION_DAYS * 86400,
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
        path="/",
    )
    return resp


@app.post("/api/logout")
def logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE_OWNER, path="/")
    return resp


@app.get("/api/settings/guest-link")
def get_guest_link(request: Request) -> dict:
    """Owner-only: the shareable link other people use to leave a message."""
    if not auth.guest_enabled():
        return {"guest_enabled": False, "url": ""}
    return {
        "guest_enabled": True,
        "url": str(request.base_url).rstrip("/") + auth.guest_url(),
    }


@app.get("/guest")
def guest_page(request: Request, code: str = ""):
    if not auth.guest_enabled():
        return HTMLResponse(
            "<html dir='rtl'><body style='font-family:Tahoma;padding:24px'>رابط الضيوف مش مفعّل.</body></html>",
            status_code=404,
        )
    if not auth.check_guest_code(code):
        return HTMLResponse(
            "<html dir='rtl'><body style='font-family:Tahoma;padding:24px'>الرابط غلط أو مش صالح.</body></html>",
            status_code=403,
        )
    resp = FileResponse(str(BASE_DIR / "guest.html"))
    resp.set_cookie(
        auth.COOKIE_GUEST,
        auth.make_session("guest"),
        max_age=auth.SESSION_DAYS * 86400,
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
        path="/",
    )
    return resp


@app.post("/api/guest/messages")
async def guest_create_message(req: GuestPublicMessageIn, request: Request):
    if not auth.guest_enabled() or not auth.verify_session(request.cookies.get(auth.COOKIE_GUEST), "guest"):
        raise HTTPException(status_code=403, detail="الرابط مش صالح — افتح رابط الضيوف تاني")
    return await _store_guest_message(req.sender_name.strip(), req.content.strip(), req.recipient, None)


# ---------------------------------------------------------------------------
# Backup / restore (owner only) — helps moving the local database to hosting
# ---------------------------------------------------------------------------
@app.get("/api/backup")
def download_backup():
    if db.is_postgres():
        raise HTTPException(
            status_code=400,
            detail="الشغل على Neon (Postgres) — البيانات محفوظة في قاعدة البيانات ومش محتاجة نسخة rafiq.db",
        )
    try:
        with memory._lock:
            c = memory._connect()
            try:
                c.execute("PRAGMA wal_checkpoint(FULL)")
            finally:
                c.close()
    except Exception:
        pass
    return FileResponse(
        str(memory.DB_PATH),
        media_type="application/octet-stream",
        filename="rafiq-backup.db",
    )


@app.post("/api/restore")
async def restore_backup(request: Request):
    import sqlite3

    if db.is_postgres():
        raise HTTPException(
            status_code=400,
            detail="الاسترجاع متاح في وضع SQLite المحلي بس — لنقل البيانات لـ Neon استخدم migrate_to_pg.py",
        )
    data = await request.body()
    if len(data) < 100 or not data.startswith(b"SQLite format 3\x00"):
        raise HTTPException(status_code=400, detail="الملف مش نسخة SQLite صالحة")
    if len(data) > 50 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="الملف كبير أوي")
    tmp = memory.DB_PATH.with_suffix(".restore.tmp")
    tmp.write_bytes(data)
    try:
        c = sqlite3.connect(str(tmp))
        try:
            ok = c.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            c.close()
    except Exception:
        ok = "error"
    if ok != "ok":
        try:
            tmp.unlink()
        except OSError:
            pass
        raise HTTPException(status_code=400, detail="النسخة فيها مشكلة")
    with memory._lock:
        for suffix in ("-wal", "-shm"):
            p = Path(str(memory.DB_PATH) + suffix)
            if p.exists():
                p.unlink()
        tmp.replace(memory.DB_PATH)
    memory.init_db()
    return {"ok": True}


# ---------------------------------------------------------------------------
# Static UI
# ---------------------------------------------------------------------------
@app.get("/")
def index() -> FileResponse:
    return FileResponse(str(BASE_DIR / "index.html"))


if (BASE_DIR / "static").is_dir():
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
