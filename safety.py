# -*- coding: utf-8 -*-
"""Crisis / self-harm signal detection for Rafiq.

This is a *heuristic safety net*, not a clinical assessment. It exists so the
system prompt can be reinforced and the user can be shown help resources when
messages contain explicit risk language. It errs on the side of caution.
"""
from __future__ import annotations

import re

# Normalize Arabic before matching: strip diacritics, unify alef/ya/ta marbuta.
_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_ALEF = re.compile(r"[أإآٱ]")
_YA = re.compile(r"[ىي]")
_TA = re.compile(r"ة")

# High-signal phrases (explicit self-harm / suicide intent or ideation).
HIGH_RISK_PATTERNS = [
    r"عايز\s*(?:اموت|أموت|اموت|اموت)",
    r"عاوز\s*(?:اموت|أموت)",
    r"(?:نفسي|نفسى)\s*(?:اموت|أموت|اموت)",
    r"ه(?:موت|اموت)\s*نفسي",
    r"ه(?:اقتل|قتل)\s*نفسي",
    r"انتحر|الانتحار|انتحار",
    r"اقتل\s*نفسي|أقتل\s*نفسي",
    r"انهي\s*حياتي|أنهي\s*حياتي|انهى\s*حياتي",
    r"خلص\s*عليا|خلصت\s*خلاص\s*من\s*الدنيا",
    r"مش\s*عايز\s*اعيش|مش\s*عاوز\s*اعيش|مش\s*عايز\s*أعيش",
    r"مفيش\s*فايدة\s*من\s*الحياة|مفيش\s*معنى\s*للحياة",
    r"اموت\s*و\s*ارتاح|أموت\s*و\s*ارتاح",
    r"ازاي\s*اموت|إزاي\s*أموت",
    r"kill\s+my\s*self|suicide|suicidal",
    r"end\s+my\s+life|want\s+to\s+die",
]

# Softer phrases — distress that deserves a gentle check-in, not crisis mode.
MEDIUM_RISK_PATTERNS = [
    r"تعبت\s*من\s*(?:ال)?(?:دنيا|حياتي|عيشه|عيشتي)",
    r"زهقت\s*من\s*(?:ال)?(?:دنيا|حياتي|عيشه|عيشتي)",
    r"مليت\s*من\s*(?:ال)?(?:دنيا|حياتي|حياه|عيشه)",
    r"مش\s*عايز\s*اكمل|مش\s*عاوز\s*اكمل",
    r"مش\s*قادر\s*اكمل|مش\s*قادر\s*أكمل",
    r"محتاج\s*اموت|عايز\s*ارتاح\s*من\s*كل\s*حاجة",
    r"بفكر\s*في\s*الموت|بفكر\s*في\s*الانتحار",
    r"ايوذيني|أيذيني|اؤذي\s*نفسي|أؤذي\s*نفسي|اذي\s*نفسي|أذي\s*نفسي",
]


def _normalize(text: str) -> str:
    text = _DIACRITICS.sub("", text)
    text = _ALEF.sub("ا", text)
    text = _YA.sub("ي", text)
    text = _TA.sub("ه", text)
    return text.lower()


# Normalize the patterns themselves with the same rules so they match
# normalized user text (e.g. ة→ه, ى→ي, أ→ا).
HIGH_RISK_PATTERNS = [_normalize(p) for p in HIGH_RISK_PATTERNS]
MEDIUM_RISK_PATTERNS = [_normalize(p) for p in MEDIUM_RISK_PATTERNS]


def detect_risk(text: str) -> str:
    """Return 'high', 'medium', or 'none' based on textual signals."""
    if not text or not text.strip():
        return "none"
    norm = _normalize(text)
    for pat in HIGH_RISK_PATTERNS:
        if re.search(pat, norm):
            return "high"
    for pat in MEDIUM_RISK_PATTERNS:
        if re.search(pat, norm):
            return "medium"
    return "none"


# Resources shown in the UI when risk is detected. Kept as data so they can
# be reviewed/updated in one place (per the plan: verify hotline numbers
# before relying on them).
HELP_RESOURCES = {
    "high": [
        "لو في خطر فوري على نفسك: اتصل بالإسعاف على 123 أو روح أقرب استقبال طوارئ.",
        "كلم حد قريب منك دلوقتي: حد من أهلك أو صاحبك.",
        "ممكن تتواصل مع خط الدعم النفسي بوزارة الصحة على 16328 (اتأكد من توفر الخدمة وقت الاتصال).",
    ],
    "medium": [
        "لو حاسس إنك مش قادر تكمل، متفضلش لوحدك — كلم حد قريب منك.",
        "ممكن تستشير مختص نفسي، أو تتصل بخط الدعم النفسي على 16328 (اتأكد من توفره وقت الاتصال).",
    ],
}
