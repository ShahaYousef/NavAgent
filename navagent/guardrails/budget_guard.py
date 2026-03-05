"""
Budget Guard — ensures the plan stays within user budget.
Provides cost breakdown per stop with running total.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List

from navagent.core.models import ItineraryItem

logger = logging.getLogger("navagent.guardrails.budget")

# Google price_level → estimated SAR cost for typical visit
PRICE_LEVEL_SAR_ESTIMATE = {
    0: 0,     # Free
    1: 30,    # Inexpensive (coffee, small entry)
    2: 80,    # Moderate (meal, mid-range entry)
    3: 200,   # Expensive
    4: 500,   # Very expensive
}

# Fallback estimate when no price data
DEFAULT_COST_PER_STOP_SAR = 50


class BudgetGuard:
    def check(
        self,
        itinerary: List[ItineraryItem],
        budget_sar: float,
    ) -> Dict[str, Any]:
        """
        Estimate total cost from verified signals only.
        Returns dict with total_cost, cost_breakdown, violations.
        """
        total_cost = 0.0
        cost_breakdown = []
        violations = []

        for item in itinerary:
            # Try to extract cost from verified cost_note
            item_cost = self._estimate_cost(item)
            total_cost += item_cost
            cost_breakdown.append(
                {
                    "item_id": item.item_id,
                    "location": item.location_name_ar or item.location_name,
                    "estimated_sar": item_cost,
                    "note": item.cost_note_ar or "تقدير تقريبي",
                    "is_verified": bool(item.evidence),
                }
            )

        # Check against budget
        if total_cost > budget_sar * 1.2:  # 20% tolerance
            violations.append(
                f"التكلفة التقديرية ({total_cost:.0f} ريال) تتجاوز الميزانية "
                f"({budget_sar:.0f} ريال) — يُنصح بمراجعة الخطة"
            )

        return {
            "total_cost": round(total_cost, 2),
            "cost_breakdown": cost_breakdown,
            "within_budget": total_cost <= budget_sar * 1.2,
            "violations": violations,
        }

    def _estimate_cost(self, item: ItineraryItem) -> float:
        """Estimate cost from verified signals (Google price_level or free flags)."""
        cost_note = item.cost_note_ar or ""

        # Free venue
        if "مجاني" in cost_note or "free" in cost_note.lower():
            return 0.0

        # Google price_level signal
        import re
        pl_match = re.search(r"price_level=(\d)", cost_note, re.IGNORECASE)
        if pl_match:
            level = int(pl_match.group(1))
            return float(PRICE_LEVEL_SAR_ESTIMATE.get(level, DEFAULT_COST_PER_STOP_SAR))

        # Level words
        level_words = {
            "اقتصادي": 1,
            "متوسط": 2,
            "مرتفع": 3,
            "فاخر": 4,
        }
        for word, level in level_words.items():
            if word in cost_note:
                return float(PRICE_LEVEL_SAR_ESTIMATE[level])

        return float(DEFAULT_COST_PER_STOP_SAR)
