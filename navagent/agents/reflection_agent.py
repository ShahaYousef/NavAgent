"""
Reflection Agent — reviews the final plan for quality, coherence, and completeness.
Uses LLM-as-judge. Decides whether replanning is needed.
"""
from __future__ import annotations

import logging
from typing import List

from pydantic import BaseModel, Field

from navagent.core.errors import PolicyViolation
from navagent.core.models import FixSuggestion, ItineraryItem
from navagent.core.state import NavState

logger = logging.getLogger("navagent.agents.reflection")


class ReflectionReport(BaseModel):
    violations: List[str] = Field(default_factory=list, description="Hard violations found in the plan")
    fix_suggestions: List[FixSuggestion] = Field(default_factory=list)
    needs_replan: bool = Field(default=False, description="True only if critical issues require replanning")
    quality_score: float = Field(default=7.0, ge=0.0, le=10.0, description="Overall quality score 0-10")
    notes_ar: str = Field(default="", description="Brief reflection notes in Arabic — NO new facts")


def _hard_checks(itinerary: List[ItineraryItem]) -> List[str]:
    """Deterministic hard checks — no LLM needed."""
    violations = []
    seen_pois = set()

    for item in itinerary:
        # Duplicate check
        if item.poi_id in seen_pois:
            violations.append(f"تكرار المكان: {item.activity} ({item.item_id})")
        seen_pois.add(item.poi_id)

        # Missing evidence check
        if not item.evidence:
            violations.append(f"لا توجد أدلة لـ: {item.activity} ({item.item_id})")

        # Time overlap check
        # (simplified: just check ordering)

    # Check time ordering
    for i in range(len(itinerary) - 1):
        # Skip comparison at day boundaries to avoid false-positive conflicts
        curr_date = itinerary[i].date
        next_date = itinerary[i + 1].date
        if not curr_date or not next_date or curr_date != next_date:
            continue
        curr_end = itinerary[i].end_time
        next_start = itinerary[i + 1].start_time
        try:
            curr_h, curr_m = map(int, curr_end.split(":"))
            next_h, next_m = map(int, next_start.split(":"))
            if curr_h * 60 + curr_m > next_h * 60 + next_m:
                violations.append(
                    f"تعارض في التوقيت: {itinerary[i].item_id} ({curr_end}) و {itinerary[i+1].item_id} ({next_start})"
                )
        except Exception:
            pass

    return violations


def _ensure_no_facts_in_reflection(text: str) -> str:
    """Strip potential factual claims from reflection notes."""
    lowered = text.lower()
    if "sar" in lowered or "ريال" in text:
        return "ملاحظات عامة حول جودة الخطة"
    return text


async def reflection_node(state: NavState, llm) -> dict:
    """
    LangGraph node: reflection_agent
    Performs hard checks + LLM quality review.
    """
    itinerary: List[ItineraryItem] = state.get("itinerary") or []
    if not itinerary:
        return {
            "violations": ["لا يوجد جدول للمراجعة"],
            "needs_replan": True,
            "current_node": "reflection_agent",
        }

    # ─── Step 1: Deterministic hard checks ────────────────────────────────────
    hard_violations = _hard_checks(itinerary)

    # ─── Step 2: LLM quality review ───────────────────────────────────────────
    items_summary = [
        {
            "item_id": it.item_id,
            "activity": it.activity,
            "category": it.poi_id[:4],  # partial for privacy
            "start_time": it.start_time,
            "end_time": it.end_time,
            "has_evidence": bool(it.evidence),
            "confidence": it.confidence,
            "has_weather": bool(it.weather_note_ar),
            "has_transit": it.transit is not None,
            "has_hours": bool(it.opening_hours_text),
        }
        for it in itinerary
    ]

    developer_msg = (
        "أنت وكيل مراجعة جودة. "
        "مهمتك: تقييم جودة الجدول بناءً على البيانات الداخلية فقط — لا تختلق حقائق. "
        "تحقق من: تسلسل منطقي، تنوع الأنشطة، توازن اليوم، توفر الأدلة. "
        "أخرج JSON صالح."
    )

    user_msg = (
        f"الخطة الحالية ({len(itinerary)} عناصر):\n{items_summary}\n\n"
        f"مشاكل صارمة مكتشفة: {hard_violations}\n\n"
        "قيّم الخطة وأنتج:\n"
        "- violations: قائمة بالمشاكل (إن وجدت) — يمكن إعادة صياغة الصارمة أو إضافة داخلية\n"
        "- fix_suggestions: اقتراحات تحسين (severity/category/message_ar/affected_items)\n"
        "- needs_replan: true فقط إذا كانت هناك مشاكل جوهرية تستحق إعادة التخطيط\n"
        "- quality_score: تقييم من 0-10\n"
        "- notes_ar: ملاحظات قصيرة عامة\n\n"
        "ممنوع ذكر أسعار/مسافات/ساعات عمل في الاقتراحات."
    )

    try:
        report: ReflectionReport = llm.generate_structured(
            ReflectionReport, developer_msg, user_msg, use_cheap_model=False
        )

        # Guardrail: sanitize reflection notes
        report.notes_ar = _ensure_no_facts_in_reflection(report.notes_ar)

        # Guard: never replan if we've already run the optimizer more than once.
        # optimizer_run_count tracks actual optimizer executions (not just replan requests).
        optimizer_run_count = state.get("optimizer_run_count") or 0
        if optimizer_run_count >= 2:
            report.needs_replan = False

        # Merge hard violations with LLM violations
        all_violations = list(dict.fromkeys(hard_violations + report.violations))

        # If hard violations exist but LLM says no replan needed — be conservative
        # Only force replan on first optimizer run to avoid infinite loops.
        critical_hard = [v for v in hard_violations if "تعارض" in v or "تكرار" in v]
        if critical_hard and not report.needs_replan and optimizer_run_count <= 1:
            report.needs_replan = True

        # Downgrade confidence for items with violations
        if all_violations:
            updated_itinerary = []
            for item in itinerary:
                if item.confidence == "Verified" and any(item.item_id in v for v in all_violations):
                    item = item.model_copy(update={"confidence": "PartiallyVerified"})
                updated_itinerary.append(item)
        else:
            updated_itinerary = itinerary

        logger.info(
            f"Reflection: quality={report.quality_score}, "
            f"violations={len(all_violations)}, "
            f"needs_replan={report.needs_replan}"
        )

        return {
            "violations": all_violations,
            "fix_suggestions": report.fix_suggestions,
            "needs_replan": report.needs_replan,
            "itinerary": updated_itinerary,
            "current_node": "reflection_agent",
        }

    except Exception as e:
        logger.error(f"Reflection LLM failed: {e}")
        # Fall back to just hard checks
        return {
            "violations": hard_violations,
            "fix_suggestions": [],
            "needs_replan": len(hard_violations) > 2,
            "current_node": "reflection_agent",
        }
