"""
Event loader for Riyadh events.

Reads from local data/riyadh_events.json (manually curated real events),
filters by user trip dates and preferences, checks ticket availability
via lightweight httpx requests, and returns matched events sorted by relevance.

No Playwright / browser needed — all real event data is already in the JSON.
"""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import List, Literal, Optional, Tuple

import httpx

from navagent.core.errors import ScraperError
from navagent.core.models import Evidence, ToolCallLog, UserRequest, VerifiedResult, WebookEvent
from navagent.core.timeutil import utc_now_iso

logger = logging.getLogger("navagent.tools.webook")

_EVENTS_JSON = Path(__file__).parent.parent.parent / "data" / "riyadh_events.json"

_SOLD_OUT_SIGNALS = [
    "sold out", "sold-out", "نفذت", "نفدت", "not available",
    "fully booked", "مباعة", "لا تتوفر تذاكر", "out of stock",
    "no tickets", "unavailable",
]

# Interest keyword → text signals to match against event name/description/tags
_INTEREST_KEYWORDS: dict = {
    "entertainment":  ["entertainment", "fun", "game", "show", "experience", "adventure", "interactive", "immersive"],
    "outdoor":        ["outdoor", "park", "nature", "forest", "garden", "beach", "open air"],
    "culture":        ["culture", "heritage", "art", "museum", "history", "traditional", "ramadan"],
    "family":         ["family", "children", "kids", "child", "all ages"],
    "food":           ["food", "dining", "restaurant", "café", "cafe", "culinary", "taste"],
    "sports":         ["sports", "fitness", "adventure", "race", "competition", "climbing"],
    "shopping":       ["shopping", "market", "mall", "souq", "bazaar"],
    "nightlife":      ["night", "evening", "show", "concert", "performance", "late"],
    # Arabic interests
    "فعاليات":        ["event", "festival", "experience", "show", "فعالية"],
    "ترفيه":          ["entertainment", "fun", "game", "show", "experience"],
    "تسوق":           ["shopping", "market", "mall"],
    "رياضة":          ["sports", "fitness", "adventure"],
    "ثقافة":          ["culture", "heritage", "art", "museum", "history"],
    "مغامرة":         ["adventure", "escape", "challenge", "game", "explore"],
    "عائلة":          ["family", "children", "kids"],
    "طبيعة":          ["outdoor", "park", "nature", "forest", "garden"],
    # Combined interest strings used by the preferences panel
    "ترفيه وفعاليات": ["entertainment", "fun", "game", "show", "experience", "festival", "event", "فعالية", "ترفيه"],
    "مطاعم ومقاهي":   ["food", "dining", "restaurant", "café", "cafe", "culinary"],
    "رياضة ومغامرة":  ["sports", "fitness", "adventure", "race", "climbing"],
}


class WebookScraper:
    """
    Loads real Riyadh events from local JSON, filters by trip dates and user
    preferences, checks live ticket availability via httpx, and returns results.
    """

    def __init__(self, timeout_s: int = 10, retries: int = 1):
        self.timeout_s = timeout_s
        self.retries = retries
        self._availability_cache: dict[str, Literal["available", "sold_out", "at_gates"]] = {}

    async def get_events(
        self,
        start_date: str,
        end_date: str,
        user_request: Optional[UserRequest] = None,
        city: str = "riyadh",
        # Legacy compat: accept date= kwarg as start_date
        date: Optional[str] = None,
        query: str = "",
    ) -> Tuple[VerifiedResult, ToolCallLog]:
        """
        Load, filter, and return events relevant to the user's trip.

        Args:
            start_date: Trip start date "YYYY-MM-DD"
            end_date:   Trip end date   "YYYY-MM-DD"
            user_request: Full UserRequest for preference-based filtering.
        Returns:
            (VerifiedResult[List[WebookEvent]], ToolCallLog)
        """
        # Legacy compat: if called with date= only
        if date and not start_date:
            start_date = date
        if not end_date:
            end_date = start_date

        t0 = time.time()
        events: List[WebookEvent] = []
        status = "ok"

        try:
            raw = self._load_events()
            active = self._filter_by_dates(raw, start_date, end_date)
            logger.info(f"Events active during {start_date}–{end_date}: {len(active)}")

            candidates = self._score_and_filter(active, user_request)
            logger.info(f"Events after preference filter: {len(candidates)}")

            events = await self._check_availability_batch(candidates)

            # Sort: available → at_gates → sold_out, then by relevance desc
            _order = {"available": 0, "at_gates": 1, "sold_out": 2}
            events.sort(key=lambda e: (_order.get(e.availability, 3), -e.relevance_score))

        except ScraperError as exc:
            logger.warning(f"Event loader: {exc}")
            status = "error"
        except Exception as exc:
            logger.error(f"Event loader unexpected error: {exc}", exc_info=True)
            status = "error"

        latency = int((time.time() - t0) * 1000)
        available_count = sum(1 for e in events if e.availability == "available")

        evidence = Evidence(
            source_type="local_db",
            source_id="riyadh_events.json",
            retrieved_at=utc_now_iso(),
            note=f"{len(events)} فعالية • {available_count} متاحة للحجز",
        )
        log = ToolCallLog(
            tool_name="event_loader",
            args={"start_date": start_date, "end_date": end_date},
            status=status,
            latency_ms=latency,
            retrieved_at=utc_now_iso(),
            evidence=evidence,
        )
        vr = VerifiedResult(
            data=events,
            source="فعاليات الرياض — قاعدة بيانات محلية",
            source_type="local_db",
            confidence=0.95 if events else 0.0,
            is_real_time=False,
        )
        return vr, log

    # ── Private helpers ──────────────────────────────────────────────────────

    def _load_events(self) -> List[dict]:
        if not _EVENTS_JSON.exists():
            raise ScraperError(f"ملف الفعاليات غير موجود: {_EVENTS_JSON}")
        with _EVENTS_JSON.open(encoding="utf-8") as f:
            data = json.load(f)
        # Support both list and {"events": [...]} formats
        if isinstance(data, list):
            return data
        return data.get("events", [])

    def _filter_by_dates(self, raw: List[dict], start_date: str, end_date: str) -> List[dict]:
        """Keep events that overlap with the trip window."""
        result = []
        for ev in raw:
            ev_start = ev.get("start_date") or "9999-12-31"
            ev_end   = ev.get("end_date")   or "0000-01-01"
            # Overlap condition: event starts before trip ends AND event ends after trip starts
            if ev_start <= end_date and ev_end >= start_date:
                result.append(ev)
        return result

    def _score_and_filter(
        self, events: List[dict], user_request: Optional[UserRequest]
    ) -> List[dict]:
        """Score events by user preferences, apply hard filters, return top-N."""
        interests: List[str] = []
        kids = False
        if user_request:
            interests = [i.lower() for i in (user_request.interests or [])]
            kids = user_request.kids

        scored = []
        for ev in events:
            # Hard filter: event explicitly restricts children and user has kids
            if kids:
                children_info = (ev.get("children_allowed") or "").lower()
                if "not allowed" in children_info or "adults only" in children_info:
                    continue

            score = self._relevance_score(ev, interests, kids)
            ev = dict(ev)  # shallow copy to avoid mutating source
            ev["_score"] = score
            scored.append(ev)

        # Sort descending by relevance, cap at 8 events
        scored.sort(key=lambda e: -e["_score"])
        return scored[:8]

    def _relevance_score(self, ev: dict, interests: List[str], kids: bool) -> float:
        """Compute relevance score [1.0 baseline] for an event vs user interests."""
        text = " ".join([
            ev.get("name_en", ""),
            ev.get("name_ar", ""),
            ev.get("description_en", ""),
            ev.get("description_ar", ""),
            " ".join(ev.get("tags", [])),
        ]).lower()

        score = 1.0  # All active events get a base score
        for interest in interests:
            if interest in text:
                score += 2.0
            for kw in _INTEREST_KEYWORDS.get(interest, [interest]):
                if kw in text:
                    score += 1.0
                    break  # only count once per interest group

        if kids and "children" in (ev.get("children_allowed") or "").lower():
            score += 1.5  # Boost family-friendly events when user has kids

        return score

    async def _check_availability_batch(self, events: List[dict]) -> List[WebookEvent]:
        """Check availability for all events concurrently."""
        import asyncio
        tasks = [self._build_event(ev) for ev in events]
        return await asyncio.gather(*tasks)

    async def _build_event(self, ev: dict) -> WebookEvent:
        booking_url = ev.get("booking_url") or ""  # guard against explicit None in JSON
        availability = await self._check_availability(booking_url)
        return WebookEvent(
            event_id=ev.get("id", ""),
            name_ar=ev.get("name_ar") or ev.get("name_en", ""),
            name_en=ev.get("name_en", ""),
            venue=ev.get("location_name", "الرياض"),
            start_date=ev.get("start_date", ""),
            end_date=ev.get("end_date", ""),
            start_time=ev.get("start_time"),
            end_time=ev.get("end_time"),
            price_sar=ev.get("price_sar"),
            price_note=ev.get("price_note"),
            is_free=bool(ev.get("is_free", False)),
            description_en=ev.get("description_en", ""),
            description_ar=ev.get("description_ar", ""),
            availability=availability,
            booking_url=booking_url,
            enjoy_url=ev.get("enjoy_url"),
            google_maps_url=ev.get("google_maps_url"),
            lat=ev.get("lat"),
            lng=ev.get("lng"),
            children_allowed=ev.get("children_allowed"),
            tags=ev.get("tags", []),
            scraped_at=utc_now_iso(),
            relevance_score=ev.get("_score", 1.0),
        )

    async def _check_availability(
        self, booking_url: str
    ) -> Literal["available", "sold_out", "at_gates"]:
        """
        Determine ticket availability:
        - Non-URL string (e.g. 'Tickets at gates') → "at_gates"
        - Fetch URL and scan for sold-out signals → "sold_out"
        - No sold-out signal found → "available"
        - Any fetch error → assume "available" (fail open)
        """
        if not booking_url or not booking_url.startswith("http"):
            return "at_gates"

        if booking_url in self._availability_cache:
            return self._availability_cache[booking_url]

        result: Literal["available", "sold_out", "at_gates"] = "available"
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_s,
                follow_redirects=True,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/120.0.0.0 Safari/537.36"
                    ),
                    "Accept-Language": "ar,en;q=0.9",
                },
            ) as client:
                resp = await client.get(booking_url)
                text = resp.text.lower()

                if any(signal in text for signal in _SOLD_OUT_SIGNALS):
                    result = "sold_out"
                # Disabled buy/book button heuristic
                elif re.search(r'disabled[^>]{0,60}(?:buy|book|احجز|شراء|purchase)', text):
                    result = "sold_out"

        except httpx.TimeoutException:
            logger.debug(f"Availability check timeout: {booking_url} — assuming available")
        except Exception as exc:
            logger.debug(f"Availability check failed for {booking_url}: {exc} — assuming available")

        self._availability_cache[booking_url] = result
        logger.info(f"Availability [{result}]: {booking_url}")
        return result
