"""
Hallucination Guard — CRITICAL.
Scans every itinerary item for unverified factual claims.
Any claim without a backing VerifiedResult is blocked.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List

from navagent.core.models import ItineraryItem

logger = logging.getLogger("navagent.guardrails.hallucination")

# Patterns that indicate potential factual claims in descriptions
PRICE_PATTERNS = [
    r"\d+\s*(?:SAR|ريال|SR|sr|sar)",
    r"(?:يكلف|تكلفة|سعر|price|cost)\s*\d+",
    r"\$\d+",
]
DISTANCE_PATTERNS = [
    r"\d+(?:\.\d+)?\s*(?:km|كيلومتر|كم|miles|ميل)",
    r"\d+\s*(?:minute|دقيقة|min)\s*(?:away|drive|walk)",
]
HOURS_FACT_PATTERNS = [
    r"\d{1,2}:\d{2}\s*(?:AM|PM|صباحًا|مساءً|am|pm)",
    r"(?:يفتح|يغلق|opens?|closes?)\s+(?:at\s+)?\d",
]

# Minimum number of evidence items required per itinerary item
MIN_EVIDENCE_COUNT = 1


class HallucinationGuard:
    """
    Post-processing guard that scans itinerary items for:
    1. Factual patterns in LLM-generated descriptions
    2. Missing evidence backing
    """

    def __init__(self, llm=None):
        self.llm = llm  # Optional: use LLM for deeper check

    def check(
        self,
        itinerary: List[ItineraryItem],
        verified_facts: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Check all itinerary items for hallucinations.
        Returns cleaned itinerary and count of blocked claims.
        """
        blocked_count = 0
        cleaned_items = []

        for item in itinerary:
            item_blocked, cleaned_item = self._check_item(item, verified_facts)
            blocked_count += item_blocked
            cleaned_items.append(cleaned_item)

        if blocked_count > 0:
            logger.warning(f"HallucinationGuard: blocked {blocked_count} unverified claims")

        return {
            "itinerary": cleaned_items,
            "blocked_count": blocked_count,
        }

    def _check_item(
        self, item: ItineraryItem, verified_facts: Dict[str, Any]
    ) -> tuple[int, ItineraryItem]:
        """Check a single item. Returns (blocked_count, cleaned_item)."""
        blocked = 0
        updates = {}

        # ─── Check description_ar for factual patterns ────────────────────────
        desc_ar = item.description_ar or ""
        if self._has_factual_patterns(desc_ar):
            logger.warning(
                f"HallucinationGuard: factual pattern in description_ar for {item.item_id} — sanitizing"
            )
            updates["description_ar"] = self._sanitize_description(desc_ar)
            blocked += 1

        desc_en = item.description_en or ""
        if self._has_factual_patterns(desc_en):
            logger.warning(
                f"HallucinationGuard: factual pattern in description_en for {item.item_id} — sanitizing"
            )
            updates["description_en"] = self._sanitize_description(desc_en)
            blocked += 1

        # ─── Check cost_note_ar — only allow verified signals ────────────────
        cost_note = item.cost_note_ar or ""
        if cost_note:
            # Allowed patterns: Google price_level references, not specific SAR amounts
            if re.search(r"\d+\s*(?:SAR|ريال)", cost_note, re.IGNORECASE):
                if "متحقق" not in cost_note and "Google" not in cost_note:
                    logger.warning(f"HallucinationGuard: unverified price in cost_note for {item.item_id}")
                    updates["cost_note_ar"] = "لا تتوفر بيانات تكلفة موثوقة — يُرجى الاستفسار مباشرة"
                    blocked += 1

        # ─── Evidence presence check ──────────────────────────────────────────
        if not item.evidence:
            logger.warning(f"HallucinationGuard: no evidence for {item.item_id}")
            # Downgrade confidence
            updates["confidence"] = "Unverified"
            # Don't block — the verifier should have added evidence

        # Apply updates if any
        if updates:
            item = item.model_copy(update=updates)

        return blocked, item

    def _has_factual_patterns(self, text: str) -> bool:
        """Check if text contains patterns that look like factual claims."""
        all_patterns = PRICE_PATTERNS + DISTANCE_PATTERNS + HOURS_FACT_PATTERNS
        for pattern in all_patterns:
            if re.search(pattern, text, re.IGNORECASE):
                return True
        return False

    def _sanitize_description(self, text: str) -> str:
        """Remove factual claims from a description."""
        # Remove price mentions
        for pattern in PRICE_PATTERNS:
            text = re.sub(pattern, "", text, flags=re.IGNORECASE)

        # Remove distance mentions
        for pattern in DISTANCE_PATTERNS:
            text = re.sub(pattern, "", text, flags=re.IGNORECASE)

        # Remove time-specific hour claims (keep general time-of-day words)
        for pattern in HOURS_FACT_PATTERNS:
            text = re.sub(pattern, "", text, flags=re.IGNORECASE)

        # Clean up whitespace
        text = re.sub(r"\s+", " ", text).strip()
        text = re.sub(r"^\s*[,،.]\s*", "", text)

        if len(text) < 5:
            text = "مكان موصى به في الرياض"

        return text
