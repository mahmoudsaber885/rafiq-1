# -*- coding: utf-8 -*-
"""Access control for hosted Rafiq.

Disabled by default (local use needs no login). When ``RAFIQ_ACCESS_PASSWORD``
is set, the owner must log in, and other people (brother/friend) use a separate
guest link protected by ``RAFIQ_GUEST_CODE`` that only lets them leave messages.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time

PASSWORD = os.environ.get("RAFIQ_ACCESS_PASSWORD", "")
GUEST_CODE = os.environ.get("RAFIQ_GUEST_CODE", "")
SECRET = os.environ.get("RAFIQ_SECRET") or hashlib.sha256(
    f"rafiq|{PASSWORD}|{GUEST_CODE}".encode("utf-8")
).hexdigest()

COOKIE_OWNER = "rafiq_session"
COOKIE_GUEST = "rafiq_guest"
SESSION_DAYS = 30


def auth_enabled() -> bool:
    return bool(PASSWORD)


def guest_enabled() -> bool:
    return bool(GUEST_CODE)


def check_password(password: str) -> bool:
    if not PASSWORD:
        return False
    return hmac.compare_digest((password or "").encode("utf-8"), PASSWORD.encode("utf-8"))


def check_guest_code(code: str) -> bool:
    if not GUEST_CODE:
        return False
    return hmac.compare_digest((code or "").encode("utf-8"), GUEST_CODE.encode("utf-8"))


def _sign(payload: str) -> str:
    sig = hmac.new(SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig[:40]}"


def _unsign(token: str | None) -> str | None:
    if not token or "." not in token:
        return None
    payload, _, sig = token.rpartition(".")
    expected = hmac.new(SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:40]
    if not hmac.compare_digest(sig, expected):
        return None
    return payload


def make_session(kind: str = "owner", days: int = SESSION_DAYS) -> str:
    exp = int(time.time()) + days * 86400
    return _sign(f"{kind}:{exp}")


def verify_session(token: str | None, kind: str = "owner") -> bool:
    payload = _unsign(token)
    if not payload:
        return False
    try:
        k, exp = payload.split(":", 1)
        return k == kind and int(exp) > int(time.time())
    except (ValueError, TypeError):
        return False


def guest_url() -> str:
    """Relative guest link (owner-only endpoint exposes it)."""
    if not GUEST_CODE:
        return ""
    import urllib.parse

    return f"/guest?code={urllib.parse.quote(GUEST_CODE, safe='')}"
