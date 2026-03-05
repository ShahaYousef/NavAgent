"""
Replanner Agent — handles dynamic replanning when constraints fail.
Called when reflection detects issues or user requests modifications.
"""
from __future__ import annotations

import logging
from typing import List

from pydantic import BaseModel, Field

from navagent.core.errors import PolicyViolation
from navagent.core.models import CandidatePOI, FixSuggestion, ItineraryItem
from navagent.core.state import NavState

logger = logging.getLogger("navagent.agents.replanner")

MAX_REPLAN_ITERATIONS = 3


class ReplanDecision(BaseModel):
    action: str = Field(description="One of: 'replace_items', 'reorder', 'add_alternative', 'reduce_budget', 'accept'")
    affected_item_ids: List[str] = Field(default_factory=list)
    reason_ar: str = Field(description="Short Arabic explanation of the replanning decision")
    new_search_query: str = Field(default="", description="If replace_items: new query for research agent")


async def replanner_node(state: NavState, llm) -> dict:
    """
    LangGraph node: replanner_agent
    Analyzes violations and fix_suggestions, decides on replanning action.
    """
    replan_count = state.get("replan_count") or 0
    if replan_count >= MAX_REPLAN_ITERATIONS:
        logger.warning(f"Max replan iterations ({MAX_REPLAN_ITERATIONS}) reached — accepting current plan")
        return {
            "needs_replan": False,
            "violations": [],
            "replan_count": replan_count,
            "current_node": "replanner_agent",
        }

    violations: List[str] = state.get("violations") or []
    fix_suggestions: List[FixSuggestion] = state.get("fix_suggestions") or []
    itinerary: List[ItineraryItem] = state.get("itinerary") or []
    candidates: List[CandidatePOI] = state.get("candidates") or []
    replan_instruction = state.get("replan_instruction") or ""
    req = state.get("user_request")

    if not violations and not fix_suggestions and not replan_instruction:
        return {"needs_replan": False, "current_node": "replanner_agent"}

    # Build context for LLM
    items_summary = [
        {
            "item_id": it.item_id,
            "poi_id": it.poi_id,
            "name": it.activity,
            "start_time": it.start_time,
            "confidence": it.confidence,
            "has_evidence": bool(it.evidence),
        }
        for it in itinerary
    ]

    suggestions_summary = [
        {
            "severity": fs.severity,
            "category": fs.category,
            "message_ar": fs.message_ar,
            "affected": fs.affected_items,
        }
        for fs in fix_suggestions[:5]
    ]

    developer_msg = (
        "أنت وكيل إعادة تخطيط. مهمتك تطبيق تعديلات المستخدم على الخطة. "
        "إذا كانت هناك تعليمات مستخدم صريحة، فهي الأولوية القصوى وتتجاوز كل قرار آخر — "
        "يجب تطبيقها بالضبط. "
        "ممنوع اختلاق معلومات. أخرج JSON صالح فقط."
    )

    # Build the user message — put user instruction FIRST and most prominently
    instruction_block = ""
    if replan_instruction:
        instruction_block = (
            f"⚠️ تعليمات المستخدم الإلزامية — يجب تطبيقها فوراً:\n"
            f"'{replan_instruction}'\n"
            f"هذا التعليم يتجاوز كل قرار آخر. اختر action يطبق هذا التعليم بالضبط.\n\n"
        )

    user_msg = (
        f"{instruction_block}"
        f"المشاكل المكتشفة:\n{violations[:5]}\n\n"
        f"اقتراحات الإصلاح:\n{suggestions_summary}\n\n"
        f"الخطة الحالية:\n{items_summary}\n\n"
        "قرر:\n"
        "- action: ماذا تفعل (replace_items / reorder / add_alternative / reduce_budget / accept)\n"
        "  • إذا طلب المستخدم إضافة/تغيير مكان → replace_items مع new_search_query يعكس الطلب\n"
        "  • إذا طلب تعديل ترتيب → reorder\n"
        "  • إذا طلب تقليل التكلفة → reduce_budget\n"
        "- affected_item_ids: item_ids المتأثرة\n"
        "- reason_ar: سبب القرار بالعربية — اذكر تعليمات المستخدم صراحةً\n"
        "- new_search_query: استعلام بحث عربي/إنجليزي دقيق يعكس طلب المستخدم"
    )

    try:
        decision: ReplanDecision = llm.generate_structured(
            ReplanDecision, developer_msg, user_msg, use_cheap_model=True
        )

        logger.info(f"Replanner decision: {decision.action} — {decision.reason_ar}")

        new_state: dict = {
            "replan_count": replan_count + 1,
            "violations": [],
            "fix_suggestions": [],
            "current_node": "replanner_agent",
        }

        if decision.action == "accept":
            new_state["needs_replan"] = False
            return new_state

        if decision.action == "reduce_budget":
            # Filter out expensive candidates
            budget_sar = getattr(req, "budget_sar", 500) if req else 500
            cheaper = [c for c in candidates if (c.price_level or 0) <= 2]
            if cheaper:
                new_state["candidates"] = cheaper
            new_state["needs_replan"] = True
            return new_state

        if decision.action in ("replace_items", "add_alternative"):
            # Signal to go back to research with new query
            search_queries = [decision.new_search_query] if decision.new_search_query else []
            if req:
                interests = getattr(req, "interests", []) or []
                search_queries.extend([f"alternatives {' '.join(interests)} Riyadh"])
            new_state["_search_queries"] = search_queries
            new_state["needs_replan"] = True
            return new_state

        if decision.action == "reorder":
            # Reorder itinerary to reduce travel (simple reverse if only 2 items)
            if len(itinerary) > 2:
                reordered = list(reversed(itinerary))
                for i, item in enumerate(reordered):
                    item.item_id = f"day1_{i + 1}"
                new_state["itinerary"] = reordered
            new_state["needs_replan"] = False
            return new_state

        # Default: accept
        new_state["needs_replan"] = False
        return new_state

    except Exception as e:
        logger.error(f"Replanner failed: {e} — accepting current plan")
        return {
            "needs_replan": False,
            "replan_count": replan_count + 1,
            "current_node": "replanner_agent",
        }
