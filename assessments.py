# -*- coding: utf-8 -*-
"""Self-assessment (screening) instruments for Rafiq.

Validated screening questionnaires that give an *indicative* result. They are
NOT a clinical diagnosis — a diagnosis needs a qualified professional.

Instruments used:
- PHQ-9 (Kroenke, Spitzer & Williams, 2001) — depression screening, public domain.
- GAD-7 (Spitzer et al., 2006) — anxiety screening, public domain.
- PSS-4 (Cohen, Kamarck & Mermelstein, 1983) — perceived stress, brief form.

Severe mental-illness screening (e.g. schizophrenia / psychosis) is NOT done
here: there is no reliable short self-screen for it, and an app must not
label someone with a severe diagnosis. A short "warning signs" checklist is
included separately for that purpose (see WARNING_SIGNS below).
"""
from __future__ import annotations

DISCLAIMER = (
    "النتيجة دي مؤشر مبدئي للفرز (Screening) ومش تشخيص طبي. "
    "التشخيص الحقيقي لازم يكون من طبيب أو معالج نفسي مختص بعد مقابلة سريرية."
)

# Scale 0-3 used by PHQ-9 and GAD-7
_FREQ_OPTIONS = [
    {"label": "ولا يوم", "value": 0},
    {"label": "أيام قليلة", "value": 1},
    {"label": "أكتر من نصف الأيام", "value": 2},
    {"label": "كل يوم تقريبًا", "value": 3},
]

# Scale 0-4 used by PSS-4
_PSS_OPTIONS = [
    {"label": "ولا مرة", "value": 0},
    {"label": "نادر جدًا", "value": 1},
    {"label": "أحيانًا", "value": 2},
    {"label": "كتير", "value": 3},
    {"label": "دايمًا", "value": 4},
]


def _band(score: int, bands: list[dict]) -> dict:
    for b in bands:
        if b["min"] <= score <= b["max"]:
            return b
    return bands[-1]


ASSESSMENTS: dict[str, dict] = {
    "phq9": {
        "id": "phq9",
        "name": "مقياس الأعراض الاكتئابية (PHQ-9)",
        "area": "اكتئاب",
        "icon": "🌧️",
        "description": (
            "9 أسئلة عن أعراض مزاجية شائعة خلال آخر أسبوعين. "
            "أداة الفرز الأكثر استخدامًا عالميًا للاكتئاب."
        ),
        "timeframe": "خلال آخر أسبوعين، قد إيه كنت مزعوج بأي حاجة من دول؟",
        "options": _FREQ_OPTIONS,
        "questions": [
            "قلة الاهتمام أو المتعة في حاجات كنت بتعملها",
            "حاسس بالحزن أو الكآبة أو فقدان الأمل",
            "صعوبة في النوم أو نوم كتير أو مش قادر تنام",
            "حاسس بالتعب أو قلة الطاقة",
            "ضعف الشهية أو الأكل بشراهة",
            "حاسس إنك فاشل أو إنك خذلت نفسك أو أهلك",
            "صعوبة في التركيز على حاجات زي القراءة أو مشاهدة التليفزيون",
            "الحركة أو الكلام ببطء شديد لدرجة إن الناس تلاحظها، أو العكس: تململ وصعوبة في الجلوس بهدوء",
            "أفكار إنك تكون أحسن حالًا لو مت، أو أفكار إنك تأذي نفسك بطريقة ما",
        ],
        "scoring": "sum",
        "bands": [
            {
                "min": 0, "max": 4, "level": "minimal",
                "label": "أعراض بسيطة جدًا",
                "summary": "مفيش مؤشر واضح لأعراض اكتئابية وقت التقييم.",
                "advice": "حافظ على روتينك وعاداتك اليومية الصحية.",
            },
            {
                "min": 5, "max": 9, "level": "mild",
                "label": "أعراض خفيفة",
                "summary": "فيه أعراض اكتئابية خفيفة.",
                "advice": "راقب حالتك، وممكن تكون المشكلة مرتبطة بظروف مؤقتة.",
            },
            {
                "min": 10, "max": 14, "level": "moderate",
                "label": "أعراض متوسطة",
                "summary": "النتيجة في المدى المتوسط، وده يستاهل اهتمام.",
                "advice": "من الأفضل تتكلم مع مختص نفسي، ولو حابب في جلسة استشارية.",
            },
            {
                "min": 15, "max": 19, "level": "moderately_severe",
                "label": "أعراض متوسطة إلى شديدة",
                "summary": "النتيجة في مدى متوسط إلى شديد.",
                "advice": "الأفضل تحدد موعد مع طبيب أو معالج نفسي في أقرب وقت ممكن.",
            },
            {
                "min": 20, "max": 27, "level": "severe",
                "label": "أعراض شديدة",
                "summary": "النتيجة في المدى الشديد.",
                "advice": "الأفضل تتواصل مع طبيب نفسي مختص في أقرب وقت.",
            },
        ],
        # Optional follow-up item (standard PHQ-9 item 10): functional impairment
        "extra_question": "لو عندك أي من الأعراض دي، قد إيه كانت بتصعّب عليك شغلك أو حياتك اليومية أو علاقاتك؟",
        "extra_options": ["ولا صعوبة", "صعوبة بسيطة", "صعوبة متوسطة", "صعوبة شديدة"],
        # Item index 9 (suicidal ideation) — any non-zero answer raises the flag
        "risk_items": {"8": 1},
    },
    "gad7": {
        "id": "gad7",
        "name": "مقياس القلق العام (GAD-7)",
        "area": "قلق",
        "icon": "🌪️",
        "description": (
            "7 أسئلة عن أعراض القلق خلال آخر أسبوعين. "
            "أداة فرز سريعة ومعتمدة للقلق العام."
        ),
        "timeframe": "خلال آخر أسبوعين، قد إيه كنت مزعوج بأي حاجة من دول؟",
        "options": _FREQ_OPTIONS,
        "questions": [
            "حاسس بالعصبية أو القلق أو التوتر",
            "مش قادر توقف أو تتحكم في القلق",
            "قلق من حاجات كتير مختلفة",
            "صعوبة في الاسترخاء",
            "تململ وصعوبة في الجلوس بهدوء",
            "سرعة الانفعال أو الانزعاج",
            "حاسس بالخوف كأن حاجة فظيعة هتحصل",
        ],
        "scoring": "sum",
        "bands": [
            {
                "min": 0, "max": 4, "level": "minimal",
                "label": "أعراض بسيطة جدًا",
                "summary": "مفيش مؤشر واضح للقلق وقت التقييم.",
                "advice": "حافظ على الروتين والراحة الكافية.",
            },
            {
                "min": 5, "max": 9, "level": "mild",
                "label": "أعراض خفيفة",
                "summary": "فيه أعراض قلق خفيفة.",
                "advice": "رياضة خفيفة وتنظيم الوقت ممكن يساعدوا.",
            },
            {
                "min": 10, "max": 14, "level": "moderate",
                "label": "أعراض متوسطة",
                "summary": "النتيجة في المدى المتوسط.",
                "advice": "الأفضل تتكلم مع مختص نفسي، وممكن تمارين التنفس والاسترخاء تساعدك.",
            },
            {
                "min": 15, "max": 21, "level": "severe",
                "label": "أعراض شديدة",
                "summary": "النتيجة في المدى الشديد.",
                "advice": "الأفضل تتواصل مع طبيب أو معالج نفسي مختص في أقرب وقت.",
            },
        ],
    },
    "pss4": {
        "id": "pss4",
        "name": "مقياس الضغط النفسي المختصر (PSS-4)",
        "area": "ضغط",
        "icon": "⚡",
        "description": (
            "4 أسئلة عن إحساسك بالضغط خلال الشهر اللي فات. "
            "نسخة مختصرة من مقياس الضغط النفسي المُدرَّس (Perceived Stress Scale)."
        ),
        "timeframe": "خلال الشهر اللي فات، قد إيه حسّيت بـ...",
        "options": _PSS_OPTIONS,
        "questions": [
            "مش قادر تتحكم في الأمور المهمة في حياتك",
            "واثق في قدرتك على التعامل مع مشاكلك الشخصية",
            "الأمور ماشية زي ما تحب",
            "الصعوبات بتراكم لحد ما مش قادر تغلبها",
        ],
        # Items 2 & 3 (index 1 & 2) are reverse-scored
        "reverse_items": [1, 2],
        "scoring": "sum",
        "bands": [
            {
                "min": 0, "max": 5, "level": "low",
                "label": "ضغط منخفض",
                "summary": "مستوى الضغط النفسي منخفض.",
                "advice": "كمّل على كده وحافظ على التوازن.",
            },
            {
                "min": 6, "max": 10, "level": "moderate",
                "label": "ضغط متوسط",
                "summary": "مستوى الضغط النفسي متوسط.",
                "advice": "خد وقت راحة، ونظّم أولوياتك، وجرب تمارين التنفس.",
            },
            {
                "min": 11, "max": 16, "level": "high",
                "label": "ضغط مرتفع",
                "summary": "مستوى الضغط النفسي مرتفع.",
                "advice": "الأفضل تتكلم مع مختص نفسي وتشوف مصادر الضغط.",
            },
        ],
    },
}

# ---------------------------------------------------------------------------
# Warning-signs checklist for severe symptoms (e.g. psychosis-like signs).
# Not a diagnosis and not an assessment — just a "talk to a specialist" flag.
# ---------------------------------------------------------------------------
WARNING_SIGNS = {
    "id": "warning_signs",
    "name": "علامات تستدعي تقييم عند مختص",
    "icon": "⚠️",
    "description": (
        "لو حاسس بأي حاجة من دي، دي مش بالضرورة مرض، لكنها علامات "
        "يستحسن تعرضها على طبيب نفسي مختص."
    ),
    "items": [
        "بسمع أصوات أو بسمع حاجات الناس مش سامعاها",
        "عندي أفكار غريبة ثابتة إن ناس بتراقبني أو بتحاول تأذيني",
        "حاسس إن فيه حاجة غريبة بتحصل في دماغي أو في جسمي",
        "مش قادر أشيل مسؤولية يومي ولا أتعامل مع الناس خالص",
        "فقدت الوعي أو نسيت حاجات كثيرة في وقت قصير",
        "عندي رغبة شديدة في أذي نفسي",
    ],
    "note": (
        "لو عندك أي واحدة من العلامات دي، الأفضل تكلم طبيب نفسي مختص في أقرب وقت. "
        "دي مش تشخيص، بس علامات تستاهل متابعة."
    ),
}


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------
def get_assessment(assessment_id: str) -> dict | None:
    return ASSESSMENTS.get(assessment_id)


def compute_result(assessment_id: str, answers: list[int], extra: int | None = None) -> dict:
    """Validate answers and compute the result dict.

    Raises ValueError for invalid input.
    """
    a = ASSESSMENTS.get(assessment_id)
    if a is None:
        raise ValueError("اختبار غير معروف")
    qs = a["questions"]
    if len(answers) != len(qs):
        raise ValueError(f"لازم تجاوب على {len(qs)} سؤال")
    allowed = {o["value"] for o in a["options"]}
    cleaned: list[int] = []
    for v in answers:
        try:
            iv = int(v)
        except (TypeError, ValueError):
            raise ValueError("إجابة غير صالحة")
        if iv not in allowed:
            raise ValueError("إجابة غير صالحة")
        cleaned.append(iv)

    reverse = set(a.get("reverse_items", []))
    max_option = max(allowed)
    total = 0
    for i, v in enumerate(cleaned):
        total += (max_option - v) if i in reverse else v

    bands = a["bands"]
    band = _band(total, bands)
    max_score = max_option * len(qs)

    flags: list[str] = []
    for idx_str, threshold in (a.get("risk_items") or {}).items():
        idx = int(idx_str)
        if idx < len(cleaned) and cleaned[idx] >= threshold:
            flags.append("self_harm_risk")

    return {
        "assessment_id": assessment_id,
        "name": a["name"],
        "area": a.get("area", ""),
        "score": total,
        "max_score": max_score,
        "level": band["level"],
        "label": band["label"],
        "summary": band["summary"],
        "advice": band["advice"],
        "flags": flags,
        "extra": extra,
        "disclaimer": DISCLAIMER,
    }


def catalog() -> list[dict]:
    """Safe public catalogue for the UI (no scoring internals)."""
    out = []
    for a in ASSESSMENTS.values():
        out.append({
            "id": a["id"],
            "name": a["name"],
            "area": a.get("area", ""),
            "icon": a.get("icon", ""),
            "description": a["description"],
            "question_count": len(a["questions"]),
            "timeframe": a["timeframe"],
            "options": a["options"],
            "has_risk_item": bool(a.get("risk_items")),
        })
    out.append({
        "id": WARNING_SIGNS["id"],
        "name": WARNING_SIGNS["name"],
        "area": "تنبيه",
        "icon": WARNING_SIGNS["icon"],
        "description": WARNING_SIGNS["description"],
        "question_count": len(WARNING_SIGNS["items"]),
        "timeframe": "",
        "options": [],
        "warning_signs": True,
    })
    return out


def public_assessment(assessment_id: str) -> dict | None:
    """Return questions + options for the UI (no band/scoring info)."""
    if assessment_id == WARNING_SIGNS["id"]:
        return {
            "id": WARNING_SIGNS["id"],
            "name": WARNING_SIGNS["name"],
            "icon": WARNING_SIGNS["icon"],
            "description": WARNING_SIGNS["description"],
            "questions": WARNING_SIGNS["items"],
            "options": [],
            "timeframe": "",
            "warning_signs": True,
            "note": WARNING_SIGNS["note"],
        }
    a = ASSESSMENTS.get(assessment_id)
    if a is None:
        return None
    res = {
        "id": a["id"],
        "name": a["name"],
        "area": a.get("area", ""),
        "icon": a.get("icon", ""),
        "description": a["description"],
        "timeframe": a["timeframe"],
        "questions": a["questions"],
        "options": a["options"],
        "disclaimer": DISCLAIMER,
    }
    if a.get("extra_question"):
        res["extra_question"] = a["extra_question"]
        res["extra_options"] = a["extra_options"]
    return res
