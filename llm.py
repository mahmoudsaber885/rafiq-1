# -*- coding: utf-8 -*-
"""LLM client for Rafiq — supports local Ollama or any OpenAI-compatible API.

The active provider/model can be changed at runtime from the app (stored in
SQLite under the ``llm_config`` setting). Environment variables only provide
the initial defaults.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

import memory

# ---------------------------------------------------------------------------
# Defaults (env overridable) — used until the user saves settings from the UI
# ---------------------------------------------------------------------------
DEFAULTS = {
    "provider": os.environ.get("RAFIQ_PROVIDER", "ollama").lower(),  # ollama | api
    "ollama_url": os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
    "ollama_model": os.environ.get("RAFIQ_OLLAMA_MODEL", "qwen3.5"),
    # Local GPU may be too small for the model (CUDA OOM). 0 = CPU only.
    "num_gpu": int(os.environ.get("RAFIQ_NUM_GPU", "0")),
    "api_preset": os.environ.get("RAFIQ_API_PRESET", "custom"),
    "api_base": os.environ.get("RAFIQ_API_BASE", "").rstrip("/"),
    "api_key": os.environ.get("RAFIQ_API_KEY", ""),
    "api_model": os.environ.get("RAFIQ_API_MODEL", ""),
    "timeout": int(os.environ.get("RAFIQ_LLM_TIMEOUT", "180")),
}

SETTING_KEY = "llm_config"

# Cloud presets (all expose an OpenAI-compatible /chat/completions endpoint).
# Keys are never stored here — the user enters their own key in the app.
PRESETS = {
    "gemini": {
        "label": "Google Gemini (AI Studio)",
        "short": "Gemini",
        "base": "https://generativelanguage.googleapis.com/v1beta/openai",
        "models": [
            "gemini-flash-lite-latest",
            "gemini-3.5-flash-lite",
            "gemini-2.5-flash-lite",
            "gemini-2.5-flash",
        ],
        "key_url": "https://aistudio.google.com/apikey",
        "free_tier": True,
        "note": "فيه طبقة مجانية (free tier) من Google AI Studio — أسرع بكتير من الموديل المحلي على الـ CPU.",
    },
    "deepseek": {
        "label": "DeepSeek",
        "short": "DeepSeek",
        "base": "https://api.deepseek.com/v1",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "key_url": "https://platform.deepseek.com/api_keys",
        "free_tier": False,
        "note": "مدفوع (رخيص) — كويس في العربي والمصري.",
    },
    "openai": {
        "label": "OpenAI",
        "short": "OpenAI",
        "base": "https://api.openai.com/v1",
        "models": ["gpt-4o-mini", "gpt-4.1-mini"],
        "key_url": "https://platform.openai.com/api-keys",
        "free_tier": False,
        "note": "مدفوع.",
    },
    "groq": {
        "label": "Groq",
        "short": "Groq",
        "base": "https://api.groq.com/openai/v1",
        "models": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
        "key_url": "https://console.groq.com/keys",
        "free_tier": True,
        "note": "سريع جدًا وفيه طبقة مجانية محدودة.",
    },
    "openrouter": {
        "label": "OpenRouter",
        "short": "OpenRouter",
        "base": "https://openrouter.ai/api/v1",
        "models": ["google/gemini-2.5-flash", "google/gemini-2.5-flash-lite"],
        "key_url": "https://openrouter.ai/keys",
        "free_tier": True,
        "note": "بوابة واحدة لموديلات كتير (منها مجاني بحدود).",
    },
    "custom": {
        "label": "أي API متوافق مع OpenAI",
        "short": "API",
        "base": "",
        "models": [],
        "key_url": "",
        "free_tier": None,
        "note": "اكتب عنوان الـ Base URL (اللي بينتهي بـ /v1 عادة) واسم الموديل.",
    },
}

PRIVACY_NOTE = (
    "لو اخترت API سحابي، رسايلك (وملخص ذاكرتك) هتتبعت للشركة اللي اخترتها. "
    "لو عايز خصوصية كاملة وبياناتك ما تخرجش من جهازك، استخدم Ollama المحلي."
)


class LLMError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Config helpers
# ---------------------------------------------------------------------------
def _coerce(cfg: dict) -> dict:
    """Normalize types / values of a config dict."""
    out = {}
    out["provider"] = "api" if str(cfg.get("provider", "ollama")).lower() == "api" else "ollama"
    out["ollama_url"] = str(cfg.get("ollama_url") or DEFAULTS["ollama_url"]).strip().rstrip("/")
    out["ollama_model"] = str(cfg.get("ollama_model") or DEFAULTS["ollama_model"]).strip()
    try:
        out["num_gpu"] = max(0, min(8, int(cfg.get("num_gpu", 0))))
    except (TypeError, ValueError):
        out["num_gpu"] = 0
    preset = str(cfg.get("api_preset") or "custom").strip().lower()
    if preset not in PRESETS:
        preset = "custom"
    out["api_preset"] = preset
    base = str(cfg.get("api_base") or "").strip().rstrip("/")
    if not base and preset in PRESETS and PRESETS[preset]["base"]:
        base = PRESETS[preset]["base"]
    out["api_base"] = base
    out["api_key"] = str(cfg.get("api_key") or "").strip()
    out["api_model"] = str(cfg.get("api_model") or "").strip()
    if not out["api_model"] and preset in PRESETS and PRESETS[preset]["models"]:
        out["api_model"] = PRESETS[preset]["models"][0]
    try:
        out["timeout"] = max(10, min(600, int(cfg.get("timeout", 180))))
    except (TypeError, ValueError):
        out["timeout"] = 180
    return out


def get_config() -> dict:
    """Effective config: env defaults merged with the saved setting."""
    cfg = dict(DEFAULTS)
    try:
        raw = memory.get_setting(SETTING_KEY)
        if raw:
            saved = json.loads(raw)
            if isinstance(saved, dict):
                cfg.update(saved)
    except Exception:
        pass
    return _coerce(cfg)


def _effective(overrides: dict | None = None) -> dict:
    cfg = get_config()
    if overrides:
        data = {k: v for k, v in overrides.items() if v is not None}
        # Empty API key in the form means "keep the saved key".
        if not data.get("api_key"):
            data.pop("api_key", None)
        # If the user switched preset without typing a base/model, use the preset's.
        preset = data.get("api_preset")
        if preset in PRESETS:
            if not data.get("api_base"):
                data["api_base"] = PRESETS[preset]["base"]
            if not data.get("api_model") and PRESETS[preset]["models"]:
                data["api_model"] = PRESETS[preset]["models"][0]
        cfg.update(data)
    return _coerce(cfg)


def save_config(data: dict) -> dict:
    """Persist settings (empty api_key keeps the previously saved key)."""
    cfg = _effective(data)
    memory.set_setting(SETTING_KEY, json.dumps(cfg, ensure_ascii=False))
    return public_config(cfg)


def reset_config() -> None:
    """Remove saved settings (back to env defaults)."""
    memory.delete_setting(SETTING_KEY)


def mask_key(key: str) -> str:
    if not key:
        return ""
    tail = key[-4:] if len(key) >= 4 else ""
    return "••••••••" + tail


def public_config(cfg: dict | None = None) -> dict:
    """Config safe to send to the browser — the API key is masked."""
    cfg = _coerce(cfg or get_config())
    out = dict(cfg)
    out["api_key"] = mask_key(cfg["api_key"])
    out["has_api_key"] = bool(cfg["api_key"])
    out["model"] = cfg["ollama_model"] if cfg["provider"] == "ollama" else cfg["api_model"]
    out["provider_label"] = provider_label(cfg)
    return out


def provider_label(cfg: dict) -> str:
    if cfg["provider"] == "ollama":
        return "Ollama محلي"
    preset = PRESETS.get(cfg.get("api_preset", "custom"), {})
    return preset.get("short") or "API"


def presets_public() -> dict:
    return {k: {kk: vv for kk, vv in v.items()} for k, v in PRESETS.items()}


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------
def _http_json(
    url: str,
    payload: dict,
    headers: dict | None = None,
    timeout: int | None = None,
) -> dict:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout or TIMEOUT_DEFAULT()) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:500]
        raise LLMError(f"HTTP {e.code} من {url}: {body}") from e
    except urllib.error.URLError as e:
        raise LLMError(f"تعذر الاتصال بـ {url}: {e.reason}") from e
    except TimeoutError as e:
        raise LLMError(f"انتهت مهلة الاتصال بـ {url}") from e


def _http_get(url: str, headers: dict | None = None, timeout: int = 10) -> dict:
    req = urllib.request.Request(url, method="GET")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:500]
        raise LLMError(f"HTTP {e.code} من {url}: {body}") from e
    except urllib.error.URLError as e:
        raise LLMError(f"تعذر الاتصال بـ {url}: {e.reason}") from e
    except TimeoutError as e:
        raise LLMError(f"انتهت مهلة الاتصال بـ {url}") from e


def TIMEOUT_DEFAULT() -> int:
    return int(DEFAULTS.get("timeout", 180))


def _strip_think(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


# ---------------------------------------------------------------------------
# Chat
# ---------------------------------------------------------------------------
def chat(
    messages: list[dict],
    temperature: float = 0.7,
    max_tokens: int = 600,
    config: dict | None = None,
) -> str:
    """Send a chat completion request and return the assistant text."""
    cfg = _coerce(config) if config else get_config()

    if cfg["provider"] == "api":
        if not (cfg["api_base"] and cfg["api_key"] and cfg["api_model"]):
            raise LLMError("إعدادات API ناقصة: لازم Base URL و API Key واسم الموديل")
        payload = {
            "model": cfg["api_model"],
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        res = _http_json(
            f"{cfg['api_base']}/chat/completions",
            payload,
            headers={"Authorization": f"Bearer {cfg['api_key']}"},
            timeout=cfg["timeout"],
        )
        try:
            choice = res["choices"][0]
            content = (choice["message"]["content"] or "").strip()
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"رد API غير متوقع: {str(res)[:300]}") from e
        if not content and choice.get("finish_reason") == "length":
            raise LLMError(
                "الموديل رجّع رد فاضي (استهلك حد التوكنز في التفكير) — جرّب موديل أسرع زي gemini-flash-lite-latest"
            )
        return _strip_think(content)

    # Local Ollama chat API
    payload = {
        "model": cfg["ollama_model"],
        "messages": messages,
        "stream": False,
        "think": False,
        "options": {
            "temperature": temperature,
            "num_predict": max_tokens,
            "num_gpu": cfg["num_gpu"],
        },
    }
    res = _http_json(f"{cfg['ollama_url']}/api/chat", payload, timeout=cfg["timeout"])
    return _strip_think((res.get("message") or {}).get("content", ""))


def is_available(config: dict | None = None) -> bool:
    """Quick health check used by the UI."""
    cfg = _coerce(config) if config else get_config()
    if cfg["provider"] == "api":
        return bool(cfg["api_base"] and cfg["api_key"] and cfg["api_model"])
    try:
        data = _http_get(f"{cfg['ollama_url']}/api/tags", timeout=4)
        models = [m.get("name", "") for m in data.get("models", [])]
        want = cfg["ollama_model"]
        return any(want == m or m.startswith(want + ":") or want in m for m in models)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Ollama helpers (model picker)
# ---------------------------------------------------------------------------
def list_ollama_models(url: str | None = None) -> list[dict]:
    """List locally installed Ollama models with basic info."""
    base = (url or get_config()["ollama_url"]).strip().rstrip("/")
    try:
        data = _http_get(f"{base}/api/tags", timeout=5)
    except LLMError as e:
        raise LLMError(f"Ollama مش شغال أو مش متاح على {base} — {e}") from e
    out = []
    for m in data.get("models", []):
        details = m.get("details") or {}
        out.append(
            {
                "name": m.get("name", ""),
                "size_gb": round((m.get("size") or 0) / 1e9, 2),
                "parameter_size": details.get("parameter_size", ""),
                "quantization": details.get("quantization_level", ""),
                "family": details.get("family", ""),
            }
        )
    out.sort(key=lambda x: x["name"])
    return out


# ---------------------------------------------------------------------------
# Connection test + remote model list
# ---------------------------------------------------------------------------
def test_connection(overrides: dict | None = None) -> dict:
    """Send a tiny request with the given (or saved) config and report latency."""
    cfg = _effective(overrides)
    model = cfg["ollama_model"] if cfg["provider"] == "ollama" else cfg["api_model"]
    started = time.monotonic()
    try:
        reply = chat(
            [{"role": "user", "content": "Reply with one word: OK"}],
            temperature=0,
            max_tokens=32,
            config=cfg,
        )
        return {
            "ok": True,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "provider": cfg["provider"],
            "provider_label": provider_label(cfg),
            "model": model,
            "reply": reply[:80],
        }
    except LLMError as e:
        return {
            "ok": False,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "provider": cfg["provider"],
            "provider_label": provider_label(cfg),
            "model": model,
            "error": str(e),
        }


def list_api_models(overrides: dict | None = None) -> list[str]:
    """Ask the configured API provider for the model ids it currently offers."""
    cfg = _effective(overrides)
    if cfg["provider"] != "api":
        raise LLMError("اختار API الأول")
    base = cfg["api_base"]
    key = cfg["api_key"]
    if not base or not key:
        raise LLMError("اكتب الـ Base URL و API Key الأول")

    if "generativelanguage.googleapis.com" in base:
        # Gemini native list endpoint (the OpenAI-compat base has no /models list).
        # Key goes in a header, never in the URL, so it can't leak via error text.
        data = _http_get(
            "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
            headers={"x-goog-api-key": key},
            timeout=15,
        )
        names = []
        for m in data.get("models", []):
            name = str(m.get("name", "")).replace("models/", "")
            methods = m.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            if not name.startswith("gemini"):
                continue
            if any(x in name for x in ("embedding", "aqa", "imagen", "veo", "tts")):
                continue
            names.append(name)
    else:
        try:
            data = _http_get(f"{base}/models", headers={"Authorization": f"Bearer {key}"}, timeout=15)
        except LLMError as e:
            raise LLMError(str(e).replace(key, "***")) from None
        names = [str(m.get("id", "")) for m in data.get("data", []) if m.get("id")]

    # De-dupe and sort (stable, readable).
    return sorted(set(names))


def extract_facts(user_message: str, extraction_prompt: str) -> list[dict]:
    """Use the LLM to extract memorable facts from the latest user message.

    Returns a list of dicts with keys fact/category/source/confidence.
    Fails silently (returns []) so chat is never blocked by extraction issues.
    """
    try:
        raw = chat(
            [
                {"role": "system", "content": extraction_prompt},
                {"role": "user", "content": user_message},
            ],
            temperature=0.1,
            max_tokens=350,
        )
    except LLMError:
        return []

    raw = raw.strip()
    # Tolerate markdown fences or leading text before the JSON array.
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.S).strip()
    m = re.search(r"\[.*\]", raw, flags=re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []

    out = []
    for item in data:
        if not isinstance(item, dict):
            continue
        fact = str(item.get("fact", "")).strip()
        if not fact or len(fact) > 300:
            continue
        try:
            conf = float(item.get("confidence", 0.7))
        except (TypeError, ValueError):
            conf = 0.7
        out.append(
            {
                "fact": fact,
                "category": str(item.get("category", "other")),
                "source": str(item.get("source", "inferred")),
                "confidence": conf,
            }
        )
    return out[:4]
