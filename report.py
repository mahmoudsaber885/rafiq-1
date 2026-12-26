# -*- coding: utf-8 -*-
"""State report for Rafiq.

Builds a periodic summary of the user's state (mood, screening assessments,
habits, life events, journal) from the local database and delivers it by
email (Gmail / any SMTP), Telegram, ntfy, or a generic webhook.
"""
from __future__ import annotations

import html as _html
import json
import re
import smtplib
import ssl
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr

import memory
import safety

REPORT_KEY = "report_config"
STATE_KEY = "report_state"

CHANNELS = ("email", "resend", "telegram", "ntfy", "webhook")
WEEKDAYS = ["الاتنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]  # 0 = Monday

HELP = {
    "gmail": (
        "لإرسال الإيميل من Gmail: فعّل التحقق بخطوتين في حساب جوجل، وبعدين اعمل "
        "App Password من myaccount.google.com/apppasswords واستخدمه هنا بدل الباسورد العادي. "
        "لو بتستخدم مزوّد تاني غيّر SMTP Host والـ Port."
    ),
    "resend": (
        "بديل Gmail SMTP للاستضافات اللي بتحجب SMTP: اعمل حساب مجاني على resend.com "
        "(من غير بطاقة)، هات الـ API Key، وابعت لنفسك من onboarding@resend.dev."
    ),
    "telegram": (
        "اعمل بوت جديد من @BotFather وخد الـ token، ابعت رسالة للبوت، وهات الـ chat_id "
        "من @userinfobot أو من getUpdates."
    ),
    "ntfy": (
        "نزّل تطبيق ntfy على الموبايل واشترك في نفس الـ topic — أو افتح "
        "https://ntfy.sh/<topic> في المتصفح. مش محتاج حساب."
    ),
    "webhook": "أي رابط بيقبل POST JSON فيه title / text / html / date.",
}

DEFAULTS = {
    "enabled": False,
    "frequency": "daily",  # daily | weekly
    "time": "20:00",       # local time HH:MM
    "weekday": 5,          # 0 = Monday ... 6 = Sunday (for weekly)
    "days": 7,             # report window in days
    "channels": [],        # subset of CHANNELS
    "email": {
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 465,
        "username": "",
        "password": "",
        "from_addr": "",
        "to_addr": "",
    },
    "telegram": {"bot_token": "", "chat_id": ""},
    "resend": {"api_key": "", "from_addr": "onboarding@resend.dev", "to_addr": ""},
    "ntfy": {"server": "https://ntfy.sh", "topic": ""},
    "webhook": {"url": ""},
}


class ReportError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
def _merge(base: dict, extra: dict) -> dict:
    out = {}
    for k, v in base.items():
        if isinstance(v, dict):
            sub = extra.get(k) if isinstance(extra.get(k), dict) else {}
            out[k] = _merge(v, sub)
        else:
            out[k] = extra[k] if k in extra else v
    return out


def _coerce(raw: dict | None) -> dict:
    cfg = _merge(DEFAULTS, raw if isinstance(raw, dict) else {})
    cfg["enabled"] = bool(cfg.get("enabled"))
    cfg["frequency"] = cfg.get("frequency") if cfg.get("frequency") in ("daily", "weekly") else "daily"
    t = str(cfg.get("time") or "20:00").strip()
    if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", t):
        t = "20:00"
    hh, mm = t.split(":")
    cfg["time"] = f"{int(hh):02d}:{mm}"
    try:
        cfg["weekday"] = max(0, min(6, int(cfg.get("weekday", 5))))
    except (TypeError, ValueError):
        cfg["weekday"] = 5
    try:
        cfg["days"] = max(1, min(30, int(cfg.get("days", 7))))
    except (TypeError, ValueError):
        cfg["days"] = 7
    ch = cfg.get("channels") or []
    if isinstance(ch, str):
        ch = [ch]
    cfg["channels"] = [c for c in CHANNELS if c in set(ch)]

    em = cfg["email"]
    em["smtp_host"] = str(em.get("smtp_host") or "smtp.gmail.com").strip()
    try:
        em["smtp_port"] = max(1, min(65535, int(em.get("smtp_port", 465))))
    except (TypeError, ValueError):
        em["smtp_port"] = 465
    for k in ("username", "password", "from_addr", "to_addr"):
        em[k] = str(em.get(k) or "").strip()

    tg = cfg["telegram"]
    for k in ("bot_token", "chat_id"):
        tg[k] = str(tg.get(k) or "").strip()

    rs = cfg["resend"]
    rs["api_key"] = str(rs.get("api_key") or "").strip()
    rs["from_addr"] = str(rs.get("from_addr") or "onboarding@resend.dev").strip()
    rs["to_addr"] = str(rs.get("to_addr") or "").strip()

    nt = cfg["ntfy"]
    nt["server"] = str(nt.get("server") or "https://ntfy.sh").strip().rstrip("/")
    nt["topic"] = str(nt.get("topic") or "").strip().strip("/")

    cfg["webhook"]["url"] = str(cfg["webhook"].get("url") or "").strip()
    return cfg


def get_config() -> dict:
    raw = None
    try:
        s = memory.get_setting(REPORT_KEY)
        if s:
            raw = json.loads(s)
    except Exception:
        raw = None
    return _coerce(raw if isinstance(raw, dict) else {})


def save_config(data: dict) -> dict:
    current = get_config()
    incoming = json.loads(json.dumps(data)) if isinstance(data, dict) else {}
    # Empty secret fields in the form mean "keep the saved value".
    em = incoming.get("email")
    if isinstance(em, dict) and not em.get("password"):
        em.pop("password", None)
    tg = incoming.get("telegram")
    if isinstance(tg, dict) and not tg.get("bot_token"):
        tg.pop("bot_token", None)
    rs = incoming.get("resend")
    if isinstance(rs, dict) and not rs.get("api_key"):
        rs.pop("api_key", None)
    cfg = _coerce(_merge(current, incoming))
    memory.set_setting(REPORT_KEY, json.dumps(cfg, ensure_ascii=False))
    return public_config(cfg)


def reset_config() -> None:
    memory.delete_setting(REPORT_KEY)
    memory.delete_setting(STATE_KEY)


def _mask(v: str) -> str:
    return ("••••••••" + v[-4:]) if v else ""


def public_config(cfg: dict | None = None) -> dict:
    """Config safe for the browser — passwords/tokens are masked."""
    cfg = _coerce(cfg) if cfg else get_config()
    out = json.loads(json.dumps(cfg))
    out["email"]["password"] = _mask(cfg["email"]["password"])
    out["email"]["has_password"] = bool(cfg["email"]["password"])
    out["telegram"]["bot_token"] = _mask(cfg["telegram"]["bot_token"])
    out["telegram"]["has_token"] = bool(cfg["telegram"]["bot_token"])
    out["resend"]["api_key"] = _mask(cfg["resend"]["api_key"])
    out["resend"]["has_key"] = bool(cfg["resend"]["api_key"])
    return out


def get_state() -> dict:
    try:
        s = memory.get_setting(STATE_KEY)
        return json.loads(s) if s else {}
    except Exception:
        return {}


def _save_state(state: dict) -> None:
    memory.set_setting(STATE_KEY, json.dumps(state, ensure_ascii=False))


# ---------------------------------------------------------------------------
# Report building
# ---------------------------------------------------------------------------
def _date(iso: str | None) -> str:
    return (iso or "")[:10]


def _esc(s) -> str:
    return _html.escape(str(s or ""))


def build_report(days: int = 7, now: datetime | None = None) -> dict:
    """Build the state report from local data.

    Returns a dict with title / text (plain, good for Telegram/ntfy) /
    html (styled RTL email) / sections (structured data).
    """
    try:
        days = max(1, min(30, int(days)))
    except (TypeError, ValueError):
        days = 7

    if now is None:
        now_local = datetime.now()
    elif now.tzinfo is None:
        now_local = now
    else:
        now_local = now.astimezone()
    now_utc = now_local.astimezone(timezone.utc)
    cutoff = (now_utc - timedelta(days=days)).isoformat(timespec="seconds")

    sections: list[dict] = []
    warnings: list[str] = []
    data: dict = {"days": days, "generated_at": now_utc.isoformat(timespec="seconds")}

    # --- Mood ---
    moods = [m for m in memory.list_moods(300) if (m.get("created_at") or "") >= cutoff]
    if moods:
        scores = [int(m["score"]) for m in moods]
        avg = sum(scores) / len(scores)
        trend = "مستقر"
        if len(scores) >= 4:
            half = len(scores) // 2
            a = sum(scores[:half]) / half
            b = sum(scores[half:]) / len(scores[half:])
            if b - a >= 0.5:
                trend = "تحسّن"
            elif a - b >= 0.5:
                trend = "انخفاض"
        latest = moods[-1]
        lines = [
            f"متوسط المزاج: {avg:.1f}/10 من {len(moods)} تسجيل (أعلى {max(scores)} — أقل {min(scores)})",
            f"الاتجاه: {trend}",
            f"آخر تسجيل ({_date(latest.get('created_at'))}): {latest['score']}/10"
            + (f" — {latest['note']}" if latest.get("note") else ""),
        ]
        sections.append({"title": "😊 المزاج", "lines": lines})
        data["mood"] = {
            "count": len(moods), "avg": round(avg, 1), "min": min(scores),
            "max": max(scores), "trend": trend, "latest": latest["score"],
        }
    else:
        sections.append({"title": "😊 المزاج", "lines": ["مفيش تسجيلات مزاج في الفترة دي."]})

    # --- Assessments (latest result per type) ---
    results = memory.list_assessment_results(100)
    latest_by_id: dict[str, dict] = {}
    for r in results:
        latest_by_id[r["assessment_id"]] = r
    if latest_by_id:
        lines = []
        for r in latest_by_id.values():
            flags = str(r.get("flags") or "")
            lines.append(
                f"{r['name']}: {r['score']}/{r['max_score']} — {r['label']} (آخر نتيجة {_date(r.get('created_at'))})"
            )
            if "self_harm_risk" in flags:
                warnings.append(
                    "آخر نتيجة PHQ-9 فيها إجابة عن أفكار إيذاء النفس — لو ده حاصل دلوقتي متفضلش لوحدك وكلم حد مختص أو طوارئ فورًا."
                )
            if r.get("level") in ("severe", "moderately_severe", "high"):
                warnings.append(
                    f"نتيجة {r['name']} في المستوى «{r['label']}» — يُفضّل تتكلم مع مختص نفسي."
                )
        sections.append({"title": "🧠 آخر نتائج التقييمات", "lines": lines})
        data["assessments"] = [
            {"id": r["assessment_id"], "score": r["score"], "max": r["max_score"], "label": r["label"]}
            for r in latest_by_id.values()
        ]
    else:
        sections.append({"title": "🧠 آخر نتائج التقييمات", "lines": ["لسه معملتش أي تقييم."]})

    # --- Habits (window) ---
    habits = memory.list_habits()
    habit_lines = []
    data["habits"] = []
    for h in habits:
        logs = [l for l in memory.list_habit_logs(h["id"], limit=200) if (l.get("created_at") or "") >= cutoff]
        if h["kind"] == "good":
            done = sum(1 for l in logs if l["status"] == "done")
            skip = sum(1 for l in logs if l["status"] == "skip")
            habit_lines.append(f"[حلوة] {h['name']}: عملتها {done} — مش النهارده {skip}")
            data["habits"].append({"name": h["name"], "kind": "good", "done": done, "skip": skip})
        else:
            slip = sum(1 for l in logs if l["status"] == "slip")
            resist = sum(1 for l in logs if l["status"] == "resist")
            habit_lines.append(f"[وحشة] {h['name']}: رجعت لها {slip} — قاومتها {resist}")
            data["habits"].append({"name": h["name"], "kind": "bad", "slip": slip, "resist": resist})
    sections.append({"title": f"🎯 العادات (آخر {days} أيام)", "lines": habit_lines or ["مفيش عادات مسجّلة."]})

    # --- Life events ---
    logs = [l for l in memory.list_life_logs(limit=300) if (l.get("created_at") or "") >= cutoff]
    counts: dict[tuple[str, str], int] = {}
    for l in logs:
        key = (l["kind"], l.get("label") or "")
        counts[key] = counts.get(key, 0) + 1
    annoy = sorted([(c, lbl) for (k, lbl), c in counts.items() if k == "annoy"], reverse=True)[:4]
    joy = sorted([(c, lbl) for (k, lbl), c in counts.items() if k == "joy"], reverse=True)[:4]
    life_lines = []
    if annoy:
        life_lines.append("ضايقني: " + "، ".join(f"{lbl} ({c})" for c, lbl in annoy))
    if joy:
        life_lines.append("فرّحني: " + "، ".join(f"{lbl} ({c})" for c, lbl in joy))
    sections.append({"title": "📌 أحداث الفترة", "lines": life_lines or ["مفيش أحداث مسجّلة في الفترة دي."]})

    # --- Journal ---
    entries = [e for e in memory.list_journal(limit=50) if (e.get("created_at") or "") >= cutoff]
    journal_lines = []
    for e in entries[:3]:
        who = "لنفسه" if e["kind"] == "self" else f"لـ{e.get('person_name') or 'شخص'}"
        snippet = (e.get("content") or "").replace("\n", " ")[:140]
        journal_lines.append(f"({_date(e.get('created_at'))}) {who}: {snippet}")
    sections.append({"title": "📝 اليومية", "lines": journal_lines or ["مفيش رسايل يومية في الفترة دي."]})

    # De-dupe warnings while keeping order.
    seen = set()
    warnings = [w for w in warnings if not (w in seen or seen.add(w))]

    title = f"📋 تقرير رفيق — حالتك النفسية ({now_local.strftime('%Y-%m-%d')})"
    period = f"الفترة: آخر {days} أيام — حتى {now_local.strftime('%Y-%m-%d %H:%M')}"

    text_lines = [title, period, ""]
    for sec in sections:
        text_lines.append(sec["title"])
        text_lines.extend("• " + ln for ln in sec["lines"])
        text_lines.append("")
    if warnings:
        text_lines.append("⚠️ ملاحظات مهمة")
        text_lines.extend("• " + w for w in warnings)
        text_lines.append("")
        if any("طوارئ" in w or "إيذاء النفس" in w for w in warnings):
            text_lines.append("موارد مساعدة:")
            text_lines.extend("• " + r for r in safety.HELP_RESOURCES["high"])
            text_lines.append("")
    text_lines.append("—")
    text_lines.append("رفيق مساعد دعم يومي ومش بديل عن مختص أو تشخيص طبي. لو حاسس بضيق شديد كلم مختص.")
    text = "\n".join(text_lines)

    html = _render_html(title, period, sections, warnings, any("إيذاء النفس" in w for w in warnings))

    return {
        "title": title,
        "period": period,
        "text": text,
        "html": html,
        "sections": sections,
        "warnings": warnings,
        "data": data,
    }


def _render_html(title: str, period: str, sections: list[dict], warnings: list[str], urgent: bool) -> str:
    parts = [
        "<!DOCTYPE html><html lang='ar' dir='rtl'><head><meta charset='utf-8'></head>",
        "<body style='margin:0;padding:20px;background:#f6f3ee;font-family:Tahoma,Segoe UI,Arial,sans-serif;color:#243040;'>",
        "<div style='max-width:640px;margin:0 auto;'>",
        f"<h2 style='margin:0 0 4px;font-size:20px;'>{_esc(title)}</h2>",
        f"<p style='margin:0 0 16px;color:#7b8794;font-size:13px;'>{_esc(period)}</p>",
    ]
    for sec in sections:
        parts.append(
            "<div style='background:#fffdf9;border:1px solid #e7e0d6;border-radius:14px;padding:14px 16px;margin-bottom:12px;'>"
            f"<h3 style='margin:0 0 8px;font-size:15px;'>{_esc(sec['title'])}</h3>"
        )
        for ln in sec["lines"]:
            parts.append(f"<p style='margin:4px 0;font-size:14px;line-height:1.8;'>{_esc(ln)}</p>")
        parts.append("</div>")
    if warnings:
        bg = "#fbeae5" if urgent else "#fdf3dc"
        border = "#f0c9bd" if urgent else "#eed9a6"
        parts.append(
            f"<div style='background:{bg};border:1px solid {border};border-radius:14px;padding:14px 16px;margin-bottom:12px;'>"
            "<h3 style='margin:0 0 8px;font-size:15px;'>⚠️ ملاحظات مهمة</h3>"
        )
        for w in warnings:
            parts.append(f"<p style='margin:4px 0;font-size:14px;line-height:1.8;'>{_esc(w)}</p>")
        if urgent:
            for r in safety.HELP_RESOURCES["high"]:
                parts.append(f"<p style='margin:4px 0;font-size:13.5px;line-height:1.8;'>• {_esc(r)}</p>")
        parts.append("</div>")
    parts.append(
        "<p style='color:#7b8794;font-size:12px;line-height:1.7;'>"
        "رفيق مساعد دعم يومي ومش بديل عن مختص أو تشخيص طبي. لو حاسس بضيق شديد كلم مختص."
        "</p></div></body></html>"
    )
    return "".join(parts)


# ---------------------------------------------------------------------------
# Delivery channels
# ---------------------------------------------------------------------------
def _post_json(url: str, payload: dict, headers: dict | None = None, timeout: int = 25) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            try:
                return json.loads(body)
            except Exception:
                return {"raw": body[:300]}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:300]
        raise ReportError(f"HTTP {e.code}: {body}") from e
    except urllib.error.URLError as e:
        raise ReportError(f"تعذر الاتصال: {e.reason}") from e
    except TimeoutError as e:
        raise ReportError("انتهت مهلة الاتصال") from e


def send_email(cfg: dict, title: str, text: str, html: str) -> None:
    em = cfg["email"]
    to_addr = em["to_addr"] or em["username"]
    from_addr = em["from_addr"] or em["username"]
    if not (em["smtp_host"] and em["username"] and em["password"] and to_addr):
        raise ReportError("إعدادات الإيميل ناقصة: الإيميل + App Password + إيميل المستلم")

    msg = EmailMessage()
    msg["Subject"] = title
    msg["From"] = formataddr(("رفيق", from_addr))
    msg["To"] = to_addr
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")

    ctx = ssl.create_default_context()
    try:
        if em["smtp_port"] == 465:
            with smtplib.SMTP_SSL(em["smtp_host"], em["smtp_port"], timeout=25, context=ctx) as s:
                s.login(em["username"], em["password"])
                s.send_message(msg)
        else:
            with smtplib.SMTP(em["smtp_host"], em["smtp_port"], timeout=25) as s:
                s.ehlo()
                if em["smtp_port"] == 587:
                    s.starttls(context=ctx)
                    s.ehlo()
                s.login(em["username"], em["password"])
                s.send_message(msg)
    except smtplib.SMTPAuthenticationError as e:
        raise ReportError(
            "فشل تسجيل الدخول للإيميل — في Gmail لازم App Password من إعدادات أمان الحساب (مش الباسورد العادي)"
        ) from e
    except (smtplib.SMTPException, OSError) as e:
        raise ReportError(f"فشل إرسال الإيميل: {e}") from e


def send_resend(cfg: dict, title: str, text: str, html: str) -> None:
    """Send the report through Resend's HTTPS API (works when SMTP is blocked)."""
    rs = cfg["resend"]
    to_addr = rs["to_addr"] or cfg["email"]["to_addr"] or cfg["email"]["username"]
    if not (rs["api_key"] and to_addr):
        raise ReportError("إعدادات Resend ناقصة: API Key + المستلم")
    payload = {
        "from": rs["from_addr"] or "onboarding@resend.dev",
        "to": [to_addr],
        "subject": title,
        "text": text,
        "html": html,
    }
    try:
        res = _post_json(
            "https://api.resend.com/emails",
            payload,
            headers={"Authorization": f"Bearer {rs['api_key']}"},
        )
    except ReportError as e:
        raise ReportError(str(e).replace(rs["api_key"], "***")) from None
    if isinstance(res, dict) and res.get("error"):
        raise ReportError(f"Resend رفض الرسالة: {res.get('error')}")


def send_telegram(cfg: dict, title: str, text: str, html: str | None = None) -> None:
    tg = cfg["telegram"]
    if not (tg["bot_token"] and tg["chat_id"]):
        raise ReportError("إعدادات Telegram ناقصة: Bot Token و Chat ID")
    url = f"https://api.telegram.org/bot{tg['bot_token']}/sendMessage"
    payload = {"chat_id": tg["chat_id"], "text": text[:4000], "disable_web_page_preview": True}
    try:
        res = _post_json(url, payload)
    except ReportError as e:
        raise ReportError(str(e).replace(tg["bot_token"], "***")) from None
    if isinstance(res, dict) and res.get("ok") is False:
        raise ReportError(f"Telegram رفض الرسالة: {res.get('description') or res}")


def send_ntfy(cfg: dict, title: str, text: str, html: str | None = None) -> None:
    nt = cfg["ntfy"]
    if not nt["topic"]:
        raise ReportError("اكتب اسم الـ topic بتاع ntfy")
    payload = {"topic": nt["topic"], "title": title, "message": text[:4000], "tags": ["clipboard"]}
    res = _post_json(nt["server"], payload)
    if isinstance(res, dict) and res.get("error"):
        raise ReportError(f"ntfy رفض الرسالة: {res.get('error')}")


def send_webhook(cfg: dict, title: str, text: str, html: str | None = None) -> None:
    url = cfg["webhook"]["url"]
    if not url:
        raise ReportError("اكتب رابط الـ Webhook")
    if not re.match(r"^https?://", url, flags=re.I):
        raise ReportError("رابط الـ Webhook لازم يبدأ بـ http:// أو https://")
    _post_json(
        url,
        {
            "title": title,
            "text": text,
            "html": html or "",
            "date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
    )


SENDERS = {
    "email": send_email,
    "resend": send_resend,
    "telegram": send_telegram,
    "ntfy": send_ntfy,
    "webhook": send_webhook,
}


def send_report(cfg: dict | None = None) -> dict:
    """Build the report and send it through every selected channel."""
    cfg = _coerce(cfg) if cfg else get_config()
    channels = cfg.get("channels") or []
    if not channels:
        raise ReportError("اختار طريقة إرسال واحدة على الأقل (إيميل / Telegram / ntfy / Webhook)")
    rep = build_report(cfg["days"])
    sent, errors = [], {}
    for ch in channels:
        try:
            SENDERS[ch](cfg, rep["title"], rep["text"], rep["html"])
            sent.append(ch)
        except ReportError as e:
            errors[ch] = str(e)
        except Exception as e:  # never let one channel crash the others
            errors[ch] = f"خطأ غير متوقع: {e}"

    state = get_state()
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    state["last_attempt_at"] = now_iso
    if sent:
        state["last_sent_at"] = now_iso
    state["last_status"] = "ok" if not errors else ("partial" if sent else "error")
    state["last_channels"] = sent
    state["last_error"] = "; ".join(f"{k}: {v}" for k, v in errors.items())[:500]
    _save_state(state)
    return {"ok": not errors, "sent": sent, "errors": errors, "title": rep["title"]}


# ---------------------------------------------------------------------------
# Scheduler
# ---------------------------------------------------------------------------
def is_due(cfg: dict, state: dict, now: datetime | None = None) -> bool:
    if not cfg.get("enabled") or not cfg.get("channels"):
        return False
    now = now or datetime.now()
    try:
        hh, mm = [int(x) for x in str(cfg.get("time", "20:00")).split(":")]
    except (ValueError, TypeError):
        hh, mm = 20, 0
    if (now.hour, now.minute) < (hh, mm):
        return False
    if cfg.get("frequency") == "weekly" and now.weekday() != int(cfg.get("weekday", 5)):
        return False
    last = state.get("last_attempt_at") or state.get("last_sent_at")
    if last:
        try:
            last_local = datetime.fromisoformat(last).astimezone()
            if last_local.date() == now.date():
                return False
        except Exception:
            pass
    return True


def maybe_send_scheduled(now: datetime | None = None) -> dict | None:
    """Called periodically by the server; sends only when a report is due."""
    cfg = get_config()
    state = get_state()
    if not is_due(cfg, state, now):
        return None
    try:
        return send_report(cfg)
    except ReportError as e:
        state = get_state()
        state.update(
            {
                "last_attempt_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "last_status": "error",
                "last_error": str(e)[:500],
            }
        )
        _save_state(state)
        return {"ok": False, "sent": [], "errors": {"report": str(e)}}
