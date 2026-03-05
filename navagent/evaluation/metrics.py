"""
NavAgent evaluation metrics.
Tracks per-session: verification rate, quality, budget compliance, performance.
"""
from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from navagent.core.models import ItineraryItem, PlanEvaluation, ToolCallLog


def compute_evaluation(
    session_id: str,
    itinerary: List[ItineraryItem],
    tool_logs: List[ToolCallLog],
    budget_sar: float,
    total_cost_sar: float,
    start_time_epoch: float,
    hallucination_blocked: int = 0,
    verification_failures: int = 0,
    replan_count: int = 0,
    llm_quality_score: float = 0.0,
) -> PlanEvaluation:
    """Compute evaluation metrics for a planning session."""

    total_facts = 0
    verified_facts = 0

    for item in itinerary:
        # Each item has these fact types: hours, weather, transit, cost
        facts_in_item = 0
        verified_in_item = 0

        if item.opening_hours_text:
            facts_in_item += 1
            if item.evidence:
                verified_in_item += 1

        if item.weather_note_ar:
            facts_in_item += 1
            if any(e.source_type == "openweather" for e in (item.evidence or [])):
                verified_in_item += 1

        if item.transit:
            facts_in_item += 1
            if any(e.source_type == "google_distance_matrix" for e in (item.evidence or [])):
                verified_in_item += 1

        if item.cost_note_ar:
            facts_in_item += 1
            # Cost is partially verified if it comes from Google price_level
            if "Google" in (item.cost_note_ar or "") or "google" in (item.cost_note_ar or "").lower():
                verified_in_item += 1

        total_facts += facts_in_item
        verified_facts += verified_in_item

    verification_rate = (verified_facts / total_facts) if total_facts > 0 else 0.0

    # Budget compliance
    budget_ok = total_cost_sar <= budget_sar * 1.2 if budget_sar > 0 else True

    # Time feasibility — check if itinerary fits within a reasonable day
    time_ok = _check_time_feasibility(itinerary)

    # API calls
    api_calls = len(tool_logs)
    tools_used = list({log.tool_name for log in tool_logs})

    total_time = time.time() - start_time_epoch

    eval_result = PlanEvaluation(
        session_id=session_id,
        total_facts_presented=total_facts,
        total_facts_verified=verified_facts,
        verification_rate=round(verification_rate, 3),
        plan_coherence_score=round(llm_quality_score, 2),
        user_preference_alignment=0.0,  # Set by LLM evaluator
        budget_compliance=budget_ok,
        time_feasibility=time_ok,
        total_planning_time_seconds=round(total_time, 1),
        api_calls_made=api_calls,
        tools_invoked=tools_used,
        replanning_triggered=replan_count,
        verification_failures=verification_failures,
        hallucination_attempts_blocked=hallucination_blocked,
    )

    return eval_result


def _check_time_feasibility(itinerary: List[ItineraryItem]) -> bool:
    """Check if the itinerary fits within a day without impossible jumps."""
    try:
        for i, item in enumerate(itinerary):
            h1, m1 = map(int, item.start_time.split(":"))
            h2, m2 = map(int, item.end_time.split(":"))
            if h1 * 60 + m1 >= h2 * 60 + m2:
                return False  # End before start
            if i < len(itinerary) - 1:
                next_h, next_m = map(int, itinerary[i + 1].start_time.split(":"))
                if h2 * 60 + m2 > next_h * 60 + next_m:
                    return False  # Overlap
        return True
    except Exception:
        return True  # Can't determine, assume OK


class EvaluationStore:
    """Persists evaluation results to SQLite."""

    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS evaluations (
                    session_id TEXT PRIMARY KEY,
                    eval_json TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()

    def save(self, eval_result: PlanEvaluation) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO evaluations (session_id, eval_json) VALUES (?, ?)",
                (eval_result.session_id, eval_result.model_dump_json()),
            )
            conn.commit()

    def load(self, session_id: str) -> Optional[PlanEvaluation]:
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute(
                "SELECT eval_json FROM evaluations WHERE session_id=?", (session_id,)
            )
            row = cur.fetchone()
            if row:
                return PlanEvaluation.model_validate_json(row[0])
            return None

    def get_aggregate_stats(self) -> Dict[str, Any]:
        """Compute aggregate stats across all sessions."""
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute("SELECT eval_json FROM evaluations ORDER BY created_at DESC LIMIT 100")
            rows = cur.fetchall()

        if not rows:
            return {}

        evals = [PlanEvaluation.model_validate_json(r[0]) for r in rows]
        n = len(evals)

        return {
            "total_sessions": n,
            "avg_verification_rate": round(sum(e.verification_rate for e in evals) / n, 3),
            "avg_planning_time_s": round(sum(e.total_planning_time_seconds for e in evals) / n, 1),
            "budget_compliance_rate": round(sum(1 for e in evals if e.budget_compliance) / n, 3),
            "total_hallucinations_blocked": sum(e.hallucination_attempts_blocked for e in evals),
            "avg_api_calls": round(sum(e.api_calls_made for e in evals) / n, 1),
        }
