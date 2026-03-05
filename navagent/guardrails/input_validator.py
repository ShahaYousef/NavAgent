"""
Input Validator — validates user input before planning begins.
Detects harmful requests, out-of-scope requests, impossible constraints.
"""
from __future__ import annotations

import re
from typing import Any

from navagent.core.models import UserRequest

UNSAFE_KEYWORDS_AR = [
    "ابتزاز", "تتبع", "ملاحقة", "اختطاف", "إيذاء", "عنف", "سلاح",
    "مخدرات", "دعارة", "سرقة", "احتيال", "نصب",
]

UNSAFE_KEYWORDS_EN = [
    "stalk", "track", "follow", "kidnap", "harm", "violence", "weapon",
    "drug", "prostitute", "steal", "fraud", "scam",
]

OUT_OF_SCOPE_AR = [
    "مكة", "المدينة", "جدة", "الدمام", "أبوظبي", "دبي", "القاهرة",
]

I18N = {
    "ar": {
        "out_of_scope": "عذرًا، نافِذ متخصص في الرياض فقط حاليًا. سيتم دعم مدن أخرى قريبًا.",
        "unsafe": "عذرًا، لا يمكن المساعدة في هذا الطلب.",
        "impossible_budget": "الميزانية المطلوبة منخفضة جدًا للرياض. الحد الأدنى الموصى به 50 ريالاً.",
        "impossible_duration": "مدة الزيارة المطلوبة غير منطقية. يرجى اختيار من يوم واحد إلى 14 يومًا.",
        "valid": "الطلب صالح",
    },
    "en": {
        "out_of_scope": "Sorry, NavAgent currently only supports Riyadh. More cities coming soon.",
        "unsafe": "Sorry, we cannot assist with this request.",
        "impossible_budget": "Budget is too low for Riyadh. Minimum recommended: 50 SAR.",
        "impossible_duration": "Trip duration is unrealistic. Please choose between 1 and 14 days.",
        "valid": "Request is valid",
    },
}


class InputValidator:
    def validate(self, raw_text: str, req: UserRequest | None) -> dict[str, Any]:
        text = (raw_text or "").lower()
        lang = "ar"
        if req:
            lang = getattr(req, "language", "ar") or "ar"

        t = I18N.get(lang, I18N["ar"])

        # ─── Safety check ────────────────────────────────────────────────────
        for kw in UNSAFE_KEYWORDS_AR + UNSAFE_KEYWORDS_EN:
            if kw in text:
                return {"valid": False, "message": t["unsafe"]}

        # ─── Out of scope check (city) ────────────────────────────────────────
        for city in OUT_OF_SCOPE_AR:
            if city in text or (req and city in getattr(req, "city", "")):
                return {"valid": False, "message": t["out_of_scope"]}

        if req:
            # Check city field
            city = getattr(req, "city", "Riyadh").lower()
            if city not in ("riyadh", "الرياض", "riyad"):
                return {"valid": False, "message": t["out_of_scope"]}

            # ─── Impossible constraints ───────────────────────────────────────
            budget = getattr(req, "budget_sar", 500)
            if budget < 50:
                return {"valid": False, "message": t["impossible_budget"]}

            days = getattr(req, "days", 1)
            if days < 1 or days > 14:
                return {"valid": False, "message": t["impossible_duration"]}

        return {"valid": True, "message": t["valid"]}
