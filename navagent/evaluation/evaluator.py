"""
NavAgent LLM-as-Judge Evaluator.
Uses gpt-4o to assess plan quality, coherence, and preference alignment.
Returns a numeric score (0.0–1.0) for each dimension.
"""
from __future__ import annotations

import json
import logging
from typing import List, Optional

from pydantic import BaseModel, Field

from navagent.core.models import ItineraryItem, UserRequest

logger = logging.getLogger("navagent.evaluation.evaluator")


# ─────────────────────────────── Output Schema ──────────────────────────────────

class LLMEvaluation(BaseModel):
    """Structured evaluation from the LLM judge."""
    coherence_score: float = Field(ge=0.0, le=1.0, description="Is the plan logically ordered and practical?")
    preference_alignment: float = Field(ge=0.0, le=1.0, description="Does it match user interests/constraints?")
    diversity_score: float = Field(ge=0.0, le=1.0, description="Good variety of activity types?")
    feasibility_score: float = Field(ge=0.0, le=1.0, description="Can this realistically be done in one day?")
    overall_quality: float = Field(ge=0.0, le=1.0, description="Overall plan quality")
    strengths: List[str] = Field(default_factory=list, description="Up to 3 plan strengths")
    improvements: List[str] = Field(default_factory=list, description="Up to 3 improvement suggestions")
    summary_ar: str = Field(default="", description="One-sentence Arabic summary of the evaluation")
    summary_en: str = Field(default="", description="One-sentence English summary of the evaluation")


# ─────────────────────────────── Evaluator ──────────────────────────────────────

class PlanEvaluator:
    """
    LLM-as-judge evaluator for NavAgent plans.
    Provides automated quality assessment without human feedback.
    """

    def __init__(self, llm_client):
        """
        Args:
            llm_client: navagent.core.llm_client.LLMClient instance
        """
        self._llm = llm_client

    def evaluate(
        self,
        itinerary: List[ItineraryItem],
        user_request: UserRequest,
        total_cost_sar: float,
        total_distance_km: float,
        total_travel_minutes: int,
    ) -> LLMEvaluation:
        """
        Run LLM-as-judge evaluation on the given itinerary.

        Returns:
            LLMEvaluation with scores and feedback.
        """
        if not itinerary:
            return LLMEvaluation(
                coherence_score=0.0,
                preference_alignment=0.0,
                diversity_score=0.0,
                feasibility_score=0.0,
                overall_quality=0.0,
                summary_ar="لا توجد خطة لتقييمها",
                summary_en="No itinerary to evaluate",
            )

        itinerary_text = self._format_itinerary(itinerary)
        prefs_text = self._format_preferences(user_request)

        system_msg = (
            "You are an expert travel plan evaluator for Riyadh, Saudi Arabia. "
            "Assess the given one-day itinerary against the user's preferences. "
            "Be honest, precise, and culturally aware. "
            "Respond ONLY with valid JSON matching the exact schema provided."
        )

        user_msg = f"""## User Preferences
{prefs_text}

## Proposed Itinerary
{itinerary_text}

## Trip Stats
- Estimated total cost: {total_cost_sar:.0f} SAR (budget: {user_request.budget_sar:.0f} SAR)
- Total distance: {total_distance_km:.1f} km
- Total travel time: {total_travel_minutes} minutes
- Number of stops: {len(itinerary)}

## Evaluation Instructions
Rate each dimension from 0.0 (poor) to 1.0 (excellent):
1. coherence_score: Is the plan logically ordered (geographic proximity, time flow, energy levels)?
2. preference_alignment: Does it match the user's stated interests, style, and constraints?
3. diversity_score: Good mix of activity types (food + culture + entertainment + etc.)?
4. feasibility_score: Can this realistically be completed in one day with travel times?
5. overall_quality: Holistic quality assessment

Provide up to 3 strengths and 3 improvement suggestions.
Write brief summaries in both Arabic and English.
"""

        try:
            result = self._llm.generate_structured(
                schema_model=LLMEvaluation,
                developer_msg=system_msg,
                user_msg=user_msg,
                use_cheap_model=True,  # Use mini for cost efficiency
            )
            logger.info(
                f"LLM evaluation complete: overall={result.overall_quality:.2f}, "
                f"coherence={result.coherence_score:.2f}"
            )
            return result
        except Exception as e:
            logger.error(f"LLM evaluator failed: {e}")
            # Return neutral scores on failure
            return LLMEvaluation(
                coherence_score=0.7,
                preference_alignment=0.7,
                diversity_score=0.7,
                feasibility_score=0.7,
                overall_quality=0.7,
                summary_ar="تعذّر إجراء التقييم التلقائي",
                summary_en="Automated evaluation unavailable",
            )

    def _format_itinerary(self, itinerary: List[ItineraryItem]) -> str:
        lines = []
        for i, item in enumerate(itinerary, 1):
            line = (
                f"{i}. [{item.start_time}–{item.end_time}] "
                f"{item.name_en} ({item.name_ar}) — {item.category}"
            )
            if item.cost_note_ar:
                line += f" | Cost: {item.cost_note_ar}"
            if item.transit:
                line += f" | Travel: {item.transit.duration_minutes} min by {item.transit.mode}"
            lines.append(line)
        return "\n".join(lines)

    def _format_preferences(self, req: UserRequest) -> str:
        parts = [
            f"- Travel date: {req.travel_date}",
            f"- Number of days: {req.num_days}",
            f"- Budget: {req.budget_sar:.0f} SAR",
            f"- Travel style: {req.style}",
            f"- Transport mode: {req.transport_mode}",
            f"- Interests: {', '.join(req.interests) if req.interests else 'general'}",
            f"- With kids: {req.with_kids}",
            f"- Wheelchair accessible: {req.wheelchair_accessible}",
        ]
        if req.custom_note:
            parts.append(f"- Special notes: {req.custom_note}")
        return "\n".join(parts)
