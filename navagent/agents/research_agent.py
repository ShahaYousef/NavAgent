"""
Research Agent — queries RAG + Google Places to find candidate places.
Merges local database results with live Google data.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Dict, List, Set

from navagent.core.models import CandidatePOI, ToolCallLog
from navagent.core.state import NavState
from navagent.core.timeutil import utc_now_iso
from navagent.tools.places_tool import PlacesTool
from navagent.tools.rag_tool import RAGTool

logger = logging.getLogger("navagent.agents.research")

# Map user-facing interest labels → matching place categories (for post-filter)
_INTEREST_TO_CATEGORIES: Dict[str, Set[str]] = {
    # Arabic
    "تراث وثقافة":      {"heritage", "culture", "museum"},
    "ترفيه وفعاليات":   {"entertainment", "theme_park", "amusement"},
    "مطاعم ومقاهي":     {"restaurants", "cafes", "food", "dining"},
    "تسوق":             {"shopping", "mall"},
    "طبيعة وحدائق":     {"outdoor", "park", "nature"},
    "رياضة ومغامرة":    {"sports", "adventure", "outdoor"},
    "عائلة وأطفال":     {"entertainment", "outdoor", "theme_park", "park"},
    "فن ومتاحف":        {"culture", "museum", "heritage", "art"},
    "فنادق وإقامة":     {"hotel", "accommodation"},
    # English
    "heritage": {"heritage", "culture", "museum"},
    "culture":  {"culture", "museum", "art", "heritage"},
    "entertainment": {"entertainment", "theme_park", "amusement"},
    "restaurants": {"restaurants", "cafes", "food", "dining"},
    "cafes":    {"cafes", "restaurants", "food"},
    "shopping": {"shopping", "mall"},
    "outdoor":  {"outdoor", "park", "nature"},
    "sports":   {"sports", "adventure", "outdoor"},
    "family":   {"entertainment", "outdoor", "theme_park", "park"},
}

# Map user interest → RAG search queries
_INTEREST_TO_QUERIES: Dict[str, List[str]] = {
    "تراث وثقافة":      ["heritage museum history Riyadh", "تراث ثقافة تاريخ الرياض"],
    "ترفيه وفعاليات":   ["entertainment fun activities Riyadh", "ترفيه فعاليات الرياض"],
    "مطاعم ومقاهي":     ["restaurants cafes dining Riyadh", "مطاعم مقاهي الرياض"],
    "تسوق":             ["shopping mall Riyadh", "تسوق مراكز تجارية الرياض"],
    "طبيعة وحدائق":     ["parks nature outdoor Riyadh", "حدائق طبيعة الرياض"],
    "رياضة ومغامرة":    ["sports adventure Riyadh", "رياضة مغامرة الرياض"],
    "عائلة وأطفال":     ["family kids activities Riyadh", "أنشطة عائلية أطفال الرياض"],
    "فن ومتاحف":        ["art museum gallery Riyadh", "فن متاحف معارض الرياض"],
    "heritage": ["heritage museum history Riyadh"],
    "culture":  ["culture art museum Riyadh"],
    "entertainment": ["entertainment Riyadh"],
    "restaurants": ["family restaurants cafes Riyadh"],
    "shopping": ["shopping mall Riyadh"],
    "outdoor":  ["parks outdoor Riyadh"],
}


def _build_search_queries(interests: List[str], state_queries: List[str]) -> List[str]:
    """Build deduplicated search queries from user interests + planner queries."""
    queries: List[str] = []
    seen: Set[str] = set()

    def add(q: str) -> None:
        if q and q not in seen:
            seen.add(q)
            queries.append(q)

    # Interest-specific queries take priority
    for interest in interests:
        for q in _INTEREST_TO_QUERIES.get(interest, []):
            add(q)
    # Also add planner-generated queries
    for q in (state_queries or []):
        add(q)
    # Fallback
    if not queries:
        add("tourist attractions Riyadh")
        add("مطاعم عائلية الرياض")

    return queries[:6]  # cap at 6 total queries


def _allowed_categories(interests: List[str]) -> Set[str]:
    """Return the set of categories allowed for the current interests. Empty = all."""
    if not interests:
        return set()
    cats: Set[str] = set()
    for interest in interests:
        cats.update(_INTEREST_TO_CATEGORIES.get(interest, set()))
    return cats


async def research_node(
    state: NavState,
    rag_tool: RAGTool,
    places_tool: PlacesTool,
) -> dict:
    """
    LangGraph node: research_agent
    Searches local RAG DB first, then supplements with Google Places.
    Returns deduplicated list of CandidatePOI sorted by rating.
    """
    req = state.get("user_request")
    if not req:
        return {"error_message": "لا يوجد طلب للبحث.", "current_node": "research_agent"}

    interests = getattr(req, "interests", []) or []
    kids = getattr(req, "kids", False)
    wheelchair = getattr(req, "wheelchair", False)

    state_queries = state.get("_search_queries") or []
    search_queries = _build_search_queries(interests, state_queries)
    allowed_cats = _allowed_categories(interests)

    tool_logs: List[ToolCallLog] = list(state.get("tool_logs") or [])
    all_candidates: List[CandidatePOI] = []
    seen_ids: set = set()

    # ─── 1. & 2. Search RAG + Google Places in parallel ──────────────────────
    rag_queries_to_run: List[str] = search_queries[:5] if rag_tool.is_populated() else []
    if not rag_queries_to_run:
        logger.warning("RAG collection is empty — skipping local DB search. Run seed_database.py first.")

    google_queries: List[str] = []
    interests_str = " ".join(interests).lower()
    if "مطاعم" in interests_str or "restaurants" in interests_str or "مطاعم ومقاهي" in interests_str:
        google_queries.append("family restaurants cafes Riyadh")
    if "حدائق" in interests_str or "outdoor" in interests_str or "طبيعة" in interests_str:
        google_queries.append("parks outdoor Riyadh")
    if "تراث" in interests_str or "heritage" in interests_str or "culture" in interests_str:
        google_queries.append("heritage museum Riyadh")
    if "ترفيه" in interests_str or "entertainment" in interests_str:
        google_queries.append("entertainment activities Riyadh")
    if "تسوق" in interests_str or "shopping" in interests_str:
        google_queries.append("shopping mall Riyadh")
    if not google_queries:
        google_queries.append("top tourist attractions Riyadh")

    gplaces_queries_to_run = google_queries[:3]

    rag_tasks = [
        rag_tool.search(query=q, kid_friendly_filter=True if kids else None, top_k=15)
        for q in rag_queries_to_run
    ]
    places_tasks = [
        places_tool.search_places(query=q, city="Riyadh")
        for q in gplaces_queries_to_run
    ]

    all_results = await asyncio.gather(*rag_tasks, *places_tasks, return_exceptions=True)

    rag_results = all_results[:len(rag_queries_to_run)]
    places_results = all_results[len(rag_queries_to_run):]

    for query, result in zip(rag_queries_to_run, rag_results):
        if isinstance(result, Exception):
            logger.warning(f"RAG search failed for query '{query}': {result}")
            continue
        vr, log = result
        tool_logs.append(log)
        if vr.data and vr.confidence > 0.3:
            for poi in vr.data:
                if poi.poi_id not in seen_ids:
                    seen_ids.add(poi.poi_id)
                    all_candidates.append(poi)

    for query, result in zip(gplaces_queries_to_run, places_results):
        if isinstance(result, Exception):
            logger.warning(f"Google Places search failed for '{query}': {result}")
            continue
        vr, log = result
        tool_logs.append(log)
        if vr.data and vr.confidence > 0.5:
            google_candidates = places_tool.result_to_candidates(vr.data)
            for poi in google_candidates:
                if poi.poi_id not in seen_ids:
                    seen_ids.add(poi.poi_id)
                    all_candidates.append(poi)

    # ─── 3. Apply filters ─────────────────────────────────────────────────────
    filtered: List[CandidatePOI] = []
    for c in all_candidates:
        if wheelchair and hasattr(c, "wheelchair_accessible") and c.wheelchair_accessible is False:
            continue
        if kids and c.kid_friendly is False:
            continue
        filtered.append(c)

    # If too aggressive, fall back to all
    if len(filtered) < 5:
        filtered = all_candidates

    # ─── 4. Interest-based category filter ───────────────────────────────────
    # Only applied when user has explicit interests AND enough candidates survive
    if allowed_cats:
        interest_filtered = [
            c for c in filtered
            if c.category in allowed_cats or not c.category
        ]
        # Require at least 8 candidates after filtering to avoid empty plans
        if len(interest_filtered) >= 8:
            filtered = interest_filtered
            logger.info(f"Interest filter applied: {len(filtered)} candidates matching {allowed_cats}")
        else:
            logger.info(
                f"Interest filter skipped (only {len(interest_filtered)} results) — keeping all {len(filtered)}"
            )

    # ─── 5. Sort by rating desc (Fix #5 is here too) ──────────────────────────
    # Primary: google_rating (prefer ≥ 4.0), secondary: similarity_score
    # Places with no rating go to the end
    filtered.sort(
        key=lambda c: (
            1 if (c.google_rating or 0) >= 4.0 else 0,
            (c.google_rating or 0) * 0.7 + (c.similarity_score or 0) * 0.3,
        ),
        reverse=True,
    )

    local_count = sum(1 for c in filtered if c.source == "local_db")
    google_count = len(filtered) - local_count
    logger.info(
        f"Research: {local_count} from local DB, {google_count} from Google Places. "
        f"Total after filters: {len(filtered)} candidates."
    )

    return {
        "candidates": filtered,
        "tool_logs": tool_logs,
        "current_node": "research_agent",
    }
