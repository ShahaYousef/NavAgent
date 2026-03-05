"""
Planner Agent — ReAct-style planning node.
Decomposes the user request into a structured list of tasks.
Uses the cheap model since this is a routing/planning task.
"""
from __future__ import annotations

import json
import logging
from datetime import date as _Date, timedelta
from pathlib import Path
from typing import List

from pydantic import BaseModel, Field, model_validator

from navagent.core.models import WebookEvent
from navagent.core.state import NavState
from navagent.core.timeutil import utc_now_iso

logger = logging.getLogger("navagent.agents.planner")


class PlannerOutput(BaseModel):
    tasks: List[str] = Field(
        description="Ordered list of subtasks to build the itinerary. Max 8 tasks. Arabic OK."
    )
    search_queries: List[str] = Field(
        description="List of search queries for the research agent. E.g. 'مطاعم عائلية الرياض'",
        default_factory=list,
    )
    needs_events: bool = Field(
        default=False,
        description="True if the user wants events/entertainment that might be on Webook.com",
    )
    notes_ar: str = Field(
        default="",
        description="Any planning notes in Arabic — NO factual claims about specific places.",
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_keys(cls, data: dict) -> dict:
        """Lowercase all keys so 'Tasks' and 'tasks' are treated identically.
        Eliminates the retry caused by the LLM returning camel-cased field names.
        """
        if isinstance(data, dict):
            return {k.lower(): v for k, v in data.items()}
        return data


async def planner_node(state: NavState, llm) -> dict:
    """
    LangGraph node: planner_agent
    Input: state with user_request
    Output: state update with plan_tasks
    """
    req = state.get("user_request")
    if not req:
        return {"error_message": "لم يتم تحديد طلب المستخدم.", "current_node": "planner_agent"}

    lang = state.get("language", "ar")
    interests = getattr(req, "interests", []) or []
    interests_str = "، ".join(interests) if interests else "عام"
    budget = getattr(req, "budget_sar", 500)
    days = getattr(req, "days", 1)
    style = getattr(req, "style", "Mid")
    kids = getattr(req, "kids", False)
    date = getattr(req, "start_date", "")
    transport = getattr(req, "transport_pref", "agent_decides")
    custom_note = getattr(req, "custom_note", "") or ""

    # ── Load seed events from local JSON (always, regardless of LLM result) ──────
    seed_events: List[WebookEvent] = []
    try:
        events_path = Path(__file__).parents[2] / "data" / "riyadh_events.json"
        if events_path.exists():
            raw_events = json.loads(events_path.read_text(encoding="utf-8"))
            # Compute trip date range
            try:
                trip_start = date
                trip_end = (
                    (_Date.fromisoformat(trip_start) + timedelta(days=days - 1)).isoformat()
                    if trip_start else trip_start
                )
            except Exception:
                trip_end = date

            for ev in raw_events:
                ev_start = ev.get("start_date") or "9999-12-31"
                ev_end = ev.get("end_date") or "0000-01-01"
                # Keep events whose date range overlaps the trip
                if ev_start <= (trip_end or "9999-12-31") and ev_end >= (trip_start or "0000-01-01"):
                    seed_events.append(WebookEvent(
                        event_id=ev.get("id") or f"seed_{len(seed_events)}",
                        name_ar=ev.get("name_ar") or "",
                        name_en=ev.get("name_en") or "",
                        venue=ev.get("location_name") or "",
                        start_date=ev.get("start_date") or "",
                        end_date=ev.get("end_date") or "",
                        start_time=ev.get("start_time"),
                        end_time=ev.get("end_time"),
                        price_sar=float(ev["price_sar"]) if ev.get("price_sar") is not None else None,
                        is_free=bool(ev.get("is_free", False)),
                        description_en=ev.get("description_en") or "",
                        description_ar=ev.get("description_ar") or "",
                        availability="available",
                        booking_url=ev.get("booking_url") or "",
                        google_maps_url=ev.get("google_maps_url"),
                        lat=ev.get("lat"),
                        lng=ev.get("lng"),
                        scraped_at=utc_now_iso(),
                    ))
            logger.info(f"Planner: seeded {len(seed_events)} events from riyadh_events.json")
    except Exception as _e:
        logger.warning(f"Planner: failed to load seed events: {_e}")

    developer_msg = (
        "أنت وكيل تخطيط متخصص في الرياض. "
        "مهمتك: تحليل طلب المستخدم وإنتاج خطة عمل واضحة للوكلاء الآخرين. "
        "ممنوع اختلاق أسماء أماكن أو حقائق. "
        "ركّز على: ما يجب البحث عنه، ما الأدوات التي تحتاجها، وكيف تنظم اليوم. "
        "أخرج JSON صالح فقط."
    )

    user_msg = (
        f"طلب المستخدم:\n"
        f"- التاريخ: {date}\n"
        f"- عدد الأيام: {days}\n"
        f"- الميزانية: {budget} ريال\n"
        f"- نمط الرحلة: {style}\n"
        f"- الاهتمامات: {interests_str}\n"
        f"- مع أطفال: {'نعم' if kids else 'لا'}\n"
        f"- وسيلة التنقل: {transport}\n"
        f"- ملاحظة المستخدم: {custom_note or 'لا توجد'}\n\n"
        "أنتج:\n"
        "1. tasks: قائمة مهام مرتبة (6-8 مهام) تصف ما يجب فعله لبناء الجدول\n"
        "2. search_queries: 3-5 استعلامات بحث عربية/إنجليزية لأنواع الأماكن\n"
        "3. needs_events: هل يريد المستخدم فعاليات؟\n"
        "4. notes_ar: ملاحظات تخطيطية بدون حقائق عن أماكن محددة"
    )

    # Inject long-term memory context if available
    prev = state.get("previous_preferences")
    if prev:
        visited = prev.get("visited_places") or []
        past_budget = prev.get("budget_sar")
        past_style = prev.get("travel_style")
        past_cats = prev.get("preferred_categories") or []

        if visited:
            visited_str = "، ".join(str(v) for v in visited[:20])
            user_msg += (
                f"\n\nتنبيه: قام المستخدم بزيارة هذه الأماكن سابقاً "
                f"(تجنّب تكرارها ما لم يُطلب ذلك صراحةً): {visited_str}"
            )
        if past_budget or past_style or past_cats:
            cats_str = "، ".join(past_cats) if past_cats else "—"
            user_msg += (
                f"\nتفضيلات سابقة للمستخدم (استخدمها كافتراضيات إذا لم يُحدِّد المستخدم خلاف ذلك): "
                f"ميزانية={past_budget} ريال، نمط={past_style}، اهتمامات={cats_str}"
            )

    try:
        result: PlannerOutput = llm.generate_structured(
            PlannerOutput, developer_msg, user_msg, use_cheap_model=True
        )

        # Determine if events should be fetched
        needs_events = result.needs_events
        if not needs_events:
            event_keywords = {
                "حفل", "فعاليات", "events", "concert", "show", "عرض",
                "ترفيه", "entertainment", "ترفيه وفعاليات",
            }
            interests_combined = " ".join(interests).lower()
            needs_events = any(kw in interests_combined for kw in event_keywords)

        logger.info(
            f"Planner: {len(result.tasks)} tasks, "
            f"{len(result.search_queries)} queries, "
            f"needs_events={needs_events}"
        )

        return {
            "plan_tasks": result.tasks,
            "current_node": "planner_agent",
            "_search_queries": result.search_queries,  # pass to research agent
            "_needs_events": needs_events,
            "webook_events": seed_events,
        }

    except Exception as e:
        logger.error(f"Planner failed: {e}")
        # Fallback: build a default plan based on interests
        default_tasks = [
            f"البحث عن أماكن في الرياض تناسب: {interests_str}",
            "التحقق من أوقات الدوام والتوفر",
            "التحقق من حالة الطقس",
            "حساب أوقات التنقل بين الأماكن",
            "التحقق من الميزانية",
            "مراجعة الخطة النهائية",
        ]
        default_queries = [
            f"tourist attractions Riyadh {interests_str}",
            f"restaurants Riyadh family",
            f"parks Riyadh outdoor",
        ]
        return {
            "plan_tasks": default_tasks,
            "current_node": "planner_agent",
            "_search_queries": default_queries,
            "_needs_events": any(
                kw in interests_str.lower()
                for kw in ["entertainment", "فعاليات", "ترفيه", "حفل", "events"]
            ),
            "webook_events": seed_events,
        }
