"""
Verifier Agent — verifies opening hours and real-time status for each candidate.
Primary path: uses stored google_place_id (from DB) for a direct Details API call — reliable and fast.
Fallback path: if no google_place_id is available, falls back to Text Search by place name.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

from navagent.core.models import CandidatePOI, Evidence, ToolCallLog
from navagent.core.state import NavState
from navagent.core.timeutil import utc_now_iso
from navagent.tools.places_tool import PlacesTool

logger = logging.getLogger("navagent.agents.verifier")

MIN_HOURS_CONFIDENCE = 0.5
MAX_CONCURRENT_VERIFICATIONS = 5  # avoid rate limiting

_DAY_MAP_AR = {
    "sunday": "الأحد", "monday": "الاثنين", "tuesday": "الثلاثاء",
    "wednesday": "الأربعاء", "thursday": "الخميس", "friday": "الجمعة",
    "saturday": "السبت",
}


async def verifier_node(
    state: NavState,
    places_tool: PlacesTool,
) -> dict:
    """
    LangGraph node: verifier_agent.
    Verifies opening hours for every candidate via Google Places.
    Uses stored google_place_id (direct Details API) when available; falls back to Text Search by name.
    """
    candidates: List[CandidatePOI] = state.get("candidates") or []
    if not candidates:
        return {
            "error_message": "لا توجد أماكن مرشحة للتحقق.",
            "current_node": "verifier_agent",
        }

    verified_facts: Dict[str, Any] = dict(state.get("verified_facts") or {})
    tool_logs: List[ToolCallLog] = list(state.get("tool_logs") or [])
    verification_failures = state.get("verification_failures") or 0

    # Verify all candidates not already in cache, up to 20 to control API cost
    to_verify = [
        c for c in candidates
        if f"hours:{c.poi_id}" not in verified_facts
    ][:20]

    logger.info(
        f"Verifier: {len(candidates)} total candidates, "
        f"{len(to_verify)} will be verified via Google Places Text Search"
    )

    semaphore = asyncio.Semaphore(MAX_CONCURRENT_VERIFICATIONS)

    async def verify_one(candidate: CandidatePOI) -> None:
        nonlocal verification_failures
        async with semaphore:
            if f"hours:{candidate.poi_id}" in verified_facts:
                return

            place_name = candidate.name_ar or candidate.name
            gplace_id = candidate.google_place_id or None
            logger.info(
                f"Verifier: fetching hours for '{place_name}' "
                f"(poi_id={candidate.poi_id}, place_id={'yes' if gplace_id else 'none'})"
            )
            try:
                vr, log = await places_tool.get_opening_hours(
                    place_name,
                    google_place_id=gplace_id,
                )
                tool_logs.append(log)

                if vr.confidence > MIN_HOURS_CONFIDENCE and vr.data:
                    hours_data = vr.data

                    # ── Write back Google rating to the candidate object ──────
                    raw_rating = hours_data.get("rating")
                    if raw_rating is not None:
                        try:
                            candidate.google_rating = float(raw_rating)
                        except (TypeError, ValueError):
                            pass
                    print(f"[VERIFIER RATING] {candidate.name} → {candidate.google_rating}")

                    verified_facts[f"hours:{candidate.poi_id}"] = {
                        "open_now": hours_data.get("open_now"),
                        "weekday_descriptions": hours_data.get("weekday_descriptions", []),
                        "hours_text": hours_data.get("hours_text", ""),
                        "rating": candidate.google_rating,
                        "retrieved_at": utc_now_iso(),
                        "source": "Google Places API",
                        "is_real_time": True,
                        "confidence": vr.confidence,
                        "evidence": {
                            "source_type": "google_places",
                            "source_id": f"details:{hours_data.get('place_id', '')}",
                            "retrieved_at": utc_now_iso(),
                            "url": "https://developers.google.com/maps/documentation/places/web-service",
                        },
                    }
                    logger.info(
                        f"Verifier: ✅ hours verified for '{place_name}' "
                        f"open_now={hours_data.get('open_now')} rating={candidate.google_rating}"
                    )
                else:
                    verification_failures += 1
                    logger.warning(
                        f"Verifier: ⚠️ low-confidence result for '{place_name}' "
                        f"(confidence={vr.confidence:.2f}) — using local DB hours"
                    )
                    _mark_from_local_db(candidate, verified_facts)

            except Exception as e:
                verification_failures += 1
                logger.error(
                    f"Verifier: ❌ exception for '{place_name}': {type(e).__name__}: {e}"
                )
                _mark_from_local_db(candidate, verified_facts)

    await asyncio.gather(*[verify_one(c) for c in to_verify], return_exceptions=True)

    # Fall back to local DB data for any remaining unverified candidates
    for candidate in candidates:
        if f"hours:{candidate.poi_id}" not in verified_facts:
            _mark_from_local_db(candidate, verified_facts)

    verified_count = sum(1 for k in verified_facts if k.startswith("hours:"))
    logger.info(
        f"Verifier: ✅ {verified_count} verified | "
        f"❌ {verification_failures} failures | "
        f"📦 {len(candidates)} total candidates"
    )

    return {
        "verified_facts": verified_facts,
        "tool_logs": tool_logs,
        "verification_failures": verification_failures,
        "current_node": "verifier_agent",
    }


def _mark_from_local_db(candidate: CandidatePOI, verified_facts: Dict) -> None:
    """Use opening_hours_dict from local DB if available, else show generic message."""
    poi_id = candidate.poi_id
    if f"hours:{poi_id}" in verified_facts:
        return

    hours_dict: Dict = getattr(candidate, "opening_hours_dict", {}) or {}
    hours_text = ""
    weekday_descriptions = []

    if hours_dict:
        lines = []
        for day_key, val in hours_dict.items():
            if not val:
                continue
            day_ar = _DAY_MAP_AR.get(day_key.lower(), day_key)
            line = f"{day_ar}: {val}"
            lines.append(line)
            weekday_descriptions.append(line)
        if lines:
            hours_text = " | ".join(lines[:3])
            if len(lines) > 3:
                hours_text += " ..."

    if not hours_text:
        hours_text = "يُرجى التحقق من المكان مباشرة"

    verified_facts[f"hours:{poi_id}"] = {
        "open_now": None,
        "weekday_descriptions": weekday_descriptions,
        "hours_text": hours_text,
        "retrieved_at": utc_now_iso(),
        "source": "قاعدة بيانات محلية | Local DB",
        "is_real_time": False,
        "confidence": 0.7,
        "evidence": {
            "source_type": "local_db",
            "source_id": f"local:{poi_id}",
            "retrieved_at": utc_now_iso(),
            "url": None,
        },
    }
