"""
NavAgent LangGraph state definition.
Uses TypedDict so LangGraph can merge state updates correctly.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict
from navagent.core.models import (
    CandidatePOI,
    FixSuggestion,
    ItineraryItem,
    PlanEvaluation,
    ToolCallLog,
    UserRequest,
    WebookEvent,
)


class NavState(TypedDict, total=False):
    # ── Identity ──────────────────────────────────────────────────────────────
    session_id: str
    trace_id: str
    language: str                     # "ar" or "en"

    # ── User input ────────────────────────────────────────────────────────────
    user_request: UserRequest
    raw_user_input: str               # original text from chat
    consent_long_term_memory: bool

    # ── Planning progress ─────────────────────────────────────────────────────
    plan_tasks: List[str]             # planner decomposition
    current_node: str                 # for UI progress display

    # ── Research results ──────────────────────────────────────────────────────
    candidates: List[CandidatePOI]

    # ── Verification facts ────────────────────────────────────────────────────
    # keyed by "hours:<poi_id>", "weather:<date>", etc.
    verified_facts: Dict[str, Any]

    # ── Built itinerary ───────────────────────────────────────────────────────
    itinerary: List[ItineraryItem]

    # ── Route / cost summaries ────────────────────────────────────────────────
    total_cost_sar: float
    total_distance_km: float
    total_travel_minutes: int

    # ── Webook events ─────────────────────────────────────────────────────────
    webook_events: List[WebookEvent]

    # ── Replanning ────────────────────────────────────────────────────────────
    replan_instruction: Optional[str]
    replan_count: int
    optimizer_run_count: int

    # ── Reflection ────────────────────────────────────────────────────────────
    violations: List[str]
    fix_suggestions: List[FixSuggestion]
    needs_replan: bool

    # ── Observability ─────────────────────────────────────────────────────────
    tool_logs: List[ToolCallLog]
    hallucination_blocked_count: int
    verification_failures: int

    # ── Evaluation ────────────────────────────────────────────────────────────
    evaluation: Optional[PlanEvaluation]

    # ── Human-in-the-loop ─────────────────────────────────────────────────────
    awaiting_user_approval: bool
    user_approved: Optional[bool]
    user_modification_request: Optional[str]

    # ── Long-term memory context (injected before graph run) ──────────────────
    previous_preferences: Optional[Dict[str, Any]]  # loaded from LongTermMemory

    # ── Final output (formatted for UI) ──────────────────────────────────────
    formatted_response: Optional[str]
    error_message: Optional[str]


def initial_state(
    session_id: str,
    user_request: UserRequest,
    trace_id: str,
    language: str = "ar",
    consent_long_term_memory: bool = False,
) -> NavState:
    """Build a clean initial state for a planning session."""
    return NavState(
        session_id=session_id,
        trace_id=trace_id,
        language=language,
        user_request=user_request,
        raw_user_input="",
        consent_long_term_memory=consent_long_term_memory,
        plan_tasks=[],
        current_node="input_processor",
        candidates=[],
        verified_facts={},
        itinerary=[],
        total_cost_sar=0.0,
        total_distance_km=0.0,
        total_travel_minutes=0,
        webook_events=[],
        replan_instruction=None,
        replan_count=0,
        optimizer_run_count=0,
        violations=[],
        fix_suggestions=[],
        needs_replan=False,
        tool_logs=[],
        hallucination_blocked_count=0,
        verification_failures=0,
        evaluation=None,
        awaiting_user_approval=False,
        user_approved=None,
        user_modification_request=None,
        previous_preferences=None,
        formatted_response=None,
        error_message=None,
    )
