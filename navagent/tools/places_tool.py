"""
Google Places API (New) tool.
Searches for places and retrieves live details: hours, rating, price_level.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx

from navagent.core.errors import ToolBadResponse
from navagent.core.models import CandidatePOI, Evidence, ToolCallLog, VerifiedResult
from navagent.core.timeutil import utc_now_iso

logger = logging.getLogger("navagent.tools.places")

# Module-level caches — shared across ALL PlacesTool instances for the lifetime
# of the process.  research_agent and verifier_agent use the same PlacesTool
# singleton but making caches module-level guarantees sharing even if a new
# instance is ever created (e.g. in tests or hot-reload).
#
# _PLACES_CACHE  keyed by place_name.lower().strip()
#   → populated by get_opening_hours() after a successful fetch.
#     A "partial" entry ({"_from_search": True}) is written by search_places()
#     so verifier can detect already-seen places; the entry is upgraded to a
#     full record (with hours) once get_opening_hours() completes.
#
# _SEARCH_CACHE  keyed by "search:{city}:{query}"
# _DETAILS_CACHE keyed by "details:{google_place_id}"
# _HOURS_CACHE   keyed by "hours:id:{google_place_id}" or "hours:name:{name}"
_PLACES_CACHE: Dict[str, Dict] = {}
_SEARCH_CACHE: Dict[str, List[Dict]] = {}
_DETAILS_CACHE: Dict[str, Dict] = {}
_HOURS_CACHE: Dict[str, Dict] = {}

PLACES_TEXT_SEARCH = "https://places.googleapis.com/v1/places:searchText"
PLACES_DETAILS = "https://places.googleapis.com/v1/places/{place_id}"
GOOGLE_MAPS_PLACE_URL = "https://www.google.com/maps/place/?q=place_id:{place_id}"


class PlacesTool:
    def __init__(self, api_key: str, timeout_s: float = 20.0):
        self.api_key = api_key
        self.timeout = timeout_s
        # Instance attrs are just aliases to module-level singletons so that
        # any code still using self._xxx continues to work unchanged.
        self._search_cache = _SEARCH_CACHE
        self._details_cache = _DETAILS_CACHE
        self._hours_cache = _HOURS_CACHE

    # ─────────────────────────── Text Search ────────────────────────────────────

    async def search_places(
        self, query: str, city: str = "Riyadh"
    ) -> Tuple[VerifiedResult, ToolCallLog]:
        """Search for places by keyword + city. Used for general discovery."""
        cache_key = f"search:{city}:{query}"
        if cache_key in _SEARCH_CACHE:
            evidence = Evidence(
                source_type="google_places",
                source_id=f"cache:{cache_key}",
                retrieved_at=utc_now_iso(),
                note="Cache hit",
            )
            log = ToolCallLog(
                tool_name="places_search",
                args={"query": query, "city": city},
                status="ok",
                latency_ms=0,
                retrieved_at=utc_now_iso(),
                evidence=evidence,
            )
            vr = VerifiedResult(
                data=self._search_cache[cache_key],
                source="Google Places API (cache)",
                source_type="google_places",
                verified_at=datetime.now(timezone.utc),
                confidence=0.9,
                is_real_time=True,
            )
            return vr, log

        t0 = time.time()
        try:
            results = await self._fetch_text_search(query, city)
            latency = int((time.time() - t0) * 1000)
            self._search_cache[cache_key] = results

            # Pre-populate _PLACES_CACHE with partial entries so verifier_agent
            # can hit the cache on its first call.  These entries are marked
            # "_from_search": True so get_opening_hours() knows hours are not
            # yet available and still makes the Details API call — but it reuses
            # the cached rating and skips the text-search leg entirely.
            for place in results:
                _name_key = place.get("name", "").lower().strip()
                if _name_key and _name_key not in _PLACES_CACHE:
                    _PLACES_CACHE[_name_key] = {
                        "place_name": place.get("name"),
                        "place_id": place.get("poi_id"),
                        "rating": place.get("rating"),
                        "user_rating_count": place.get("user_rating_count"),
                        "open_now": None,
                        "weekday_descriptions": [],
                        "hours_text": "",
                        "is_available": False,
                        "_from_search": True,  # partial — no hours yet
                    }

            evidence = Evidence(
                source_type="google_places",
                source_id=f"textsearch:{city}:{query}",
                retrieved_at=utc_now_iso(),
                url="https://developers.google.com/maps/documentation/places/web-service",
            )
            log = ToolCallLog(
                tool_name="places_search",
                args={"query": query, "city": city},
                status="ok",
                latency_ms=latency,
                retrieved_at=utc_now_iso(),
                evidence=evidence,
            )
            vr = VerifiedResult(
                data=results,
                source="Google Places API",
                source_type="google_places",
                verified_at=datetime.now(timezone.utc),
                confidence=0.95,
                is_real_time=True,
            )
            return vr, log

        except Exception as e:
            latency = int((time.time() - t0) * 1000)
            logger.error(
                f"PlacesTool search error [{type(e).__name__}]: {e}\n"
                f"  query='{query}' city='{city}'"
            )
            log = ToolCallLog(
                tool_name="places_search",
                args={"query": query, "city": city},
                status="error",
                latency_ms=latency,
                retrieved_at=utc_now_iso(),
                error_type=type(e).__name__,
                error_msg=str(e)[:200],
            )
            vr = VerifiedResult(
                data=[],
                source="Google Places API (failed)",
                source_type="google_places",
                verified_at=datetime.now(timezone.utc),
                confidence=0.0,
                is_real_time=True,
            )
            return vr, log

    # ─────────────────────────── Place Details ───────────────────────────────────

    async def get_place_details(
        self,
        google_place_id: str,
    ) -> Tuple[VerifiedResult, ToolCallLog]:
        """
        Fetch all live details for a place using its stored google_place_id.
        Returns: rating, price_level, opening_hours.

        This is the primary method for fetching dynamic data. It goes directly to the
        Place Details API — no text search required — which means no risk of matching
        the wrong place due to duplicate names.
        """
        cache_key = f"details:{google_place_id}"
        if cache_key in self._details_cache:
            evidence = Evidence(
                source_type="google_places",
                source_id=f"cache:{cache_key}",
                retrieved_at=utc_now_iso(),
                note="Cache hit",
            )
            log = ToolCallLog(
                tool_name="place_details",
                args={"google_place_id": google_place_id},
                status="ok",
                latency_ms=0,
                retrieved_at=utc_now_iso(),
                evidence=evidence,
            )
            vr = VerifiedResult(
                data=self._details_cache[cache_key],
                source="Google Places API (cache)",
                source_type="google_places",
                verified_at=datetime.now(timezone.utc),
                confidence=0.9,
                is_real_time=True,
            )
            return vr, log

        t0 = time.time()
        try:
            raw = await self._fetch_place_details(google_place_id)
            latency = int((time.time() - t0) * 1000)

            roh = raw.get("regularOpeningHours", {}) or {}
            weekday_desc = roh.get("weekdayDescriptions", [])

            details = {
                "google_place_id": google_place_id,
                "rating": raw.get("rating"),
                "user_rating_count": raw.get("userRatingCount"),
                "price_level": raw.get("priceLevel"),
                "open_now": roh.get("openNow"),
                "weekday_descriptions": weekday_desc,
                "hours_text": " | ".join((weekday_desc or [])[:3]),
                "is_available": len(weekday_desc) > 0,
                "google_maps_url": raw.get("googleMapsUri") or GOOGLE_MAPS_PLACE_URL.format(
                    place_id=google_place_id
                ),
            }
            self._details_cache[cache_key] = details

            evidence = Evidence(
                source_type="google_places",
                source_id=f"details:{google_place_id}",
                retrieved_at=utc_now_iso(),
                url="https://developers.google.com/maps/documentation/places/web-service/place-details",
            )
            log = ToolCallLog(
                tool_name="place_details",
                args={"google_place_id": google_place_id},
                status="ok",
                latency_ms=latency,
                retrieved_at=utc_now_iso(),
                evidence=evidence,
            )
            vr = VerifiedResult(
                data=details,
                source="Google Places API",
                source_type="google_places",
                verified_at=datetime.now(timezone.utc),
                confidence=0.95,
                is_real_time=True,
            )
            return vr, log

        except Exception as e:
            latency = int((time.time() - t0) * 1000)
            logger.error(
                f"PlacesTool get_place_details error [{type(e).__name__}] "
                f"for place_id='{google_place_id}': {e}"
            )
            log = ToolCallLog(
                tool_name="place_details",
                args={"google_place_id": google_place_id},
                status="error",
                latency_ms=latency,
                retrieved_at=utc_now_iso(),
                error_type=type(e).__name__,
                error_msg=str(e)[:200],
            )
            vr = VerifiedResult(
                data={"google_place_id": google_place_id, "is_available": False},
                source="Google Places API (failed)",
                source_type="google_places",
                verified_at=datetime.now(timezone.utc),
                confidence=0.0,
                is_real_time=True,
            )
            return vr, log

    # ─────────────────────────── Opening Hours ───────────────────────────────────

    async def get_opening_hours(
        self,
        place_name: str,
        google_place_id: Optional[str] = None,
    ) -> Tuple[VerifiedResult, ToolCallLog]:
        """
        Fetch verified opening hours for a place.

        Primary path (reliable): if google_place_id is provided, calls the Details API
        directly — no text search, no risk of wrong-place matches.

        Fallback path: if no google_place_id, performs a Text Search by name.
        This fallback exists for edge cases but should be avoided where possible
        since duplicate place names can cause mismatches.
        """
        # Module-level cache check — avoids duplicate API calls between agents.
        # A "_from_search" entry means research_agent saw this place but hours
        # are not yet available; we fall through to fetch the Details API so we
        # get real opening hours, then upgrade the cache entry.
        _name_key = place_name.lower().strip()
        if _name_key in _PLACES_CACHE and not _PLACES_CACHE[_name_key].get("_from_search"):
            cached = _PLACES_CACHE[_name_key]
            print(f"[CACHE HIT] {place_name}")
            logger.info(f"[CACHE HIT] {place_name}")
            evidence = Evidence(
                source_type="google_places",
                source_id=f"module_cache:{_name_key}",
                retrieved_at=utc_now_iso(),
                note="Module cache hit",
            )
            log = ToolCallLog(
                tool_name="opening_hours",
                args={"place_name": place_name, "google_place_id": google_place_id},
                status="ok",
                latency_ms=0,
                retrieved_at=utc_now_iso(),
                evidence=evidence,
            )
            vr = VerifiedResult(
                data=cached,
                source="Google Places API (module cache)",
                source_type="google_places",
                verified_at=datetime.now(timezone.utc),
                confidence=0.9,
                is_real_time=True,
            )
            return vr, log

        # Primary path: use stored place_id directly
        if google_place_id:
            cache_key = f"hours:id:{google_place_id}"
            if cache_key in self._hours_cache:
                evidence = Evidence(
                    source_type="google_places",
                    source_id=f"cache:{cache_key}",
                    retrieved_at=utc_now_iso(),
                    note="Cache hit",
                )
                log = ToolCallLog(
                    tool_name="opening_hours",
                    args={"google_place_id": google_place_id},
                    status="ok",
                    latency_ms=0,
                    retrieved_at=utc_now_iso(),
                    evidence=evidence,
                )
                vr = VerifiedResult(
                    data=self._hours_cache[cache_key],
                    source="Google Places API (cache)",
                    source_type="google_places",
                    verified_at=datetime.now(timezone.utc),
                    confidence=0.9,
                    is_real_time=True,
                )
                return vr, log

            t0 = time.time()
            try:
                details = await self._fetch_place_details(google_place_id)
                latency = int((time.time() - t0) * 1000)

                roh = details.get("regularOpeningHours", {}) or {}
                weekday_desc = roh.get("weekdayDescriptions", [])
                open_now = roh.get("openNow")

                rating = details.get("rating")
                hours_data = {
                    "place_name": place_name,
                    "place_id": google_place_id,
                    "open_now": open_now,
                    "weekday_descriptions": weekday_desc or [],
                    "hours_text": " | ".join((weekday_desc or [])[:3]),
                    "is_available": len(weekday_desc) > 0,
                    "rating": rating,
                    "user_rating_count": details.get("userRatingCount"),
                }
                self._hours_cache[cache_key] = hours_data
                _PLACES_CACHE[place_name.lower().strip()] = hours_data

                evidence = Evidence(
                    source_type="google_places",
                    source_id=f"details:{google_place_id}",
                    retrieved_at=utc_now_iso(),
                    url="https://developers.google.com/maps/documentation/places/web-service/place-details",
                )
                log = ToolCallLog(
                    tool_name="opening_hours",
                    args={"place_name": place_name, "google_place_id": google_place_id},
                    status="ok",
                    latency_ms=latency,
                    retrieved_at=utc_now_iso(),
                    evidence=evidence,
                )
                vr = VerifiedResult(
                    data=hours_data,
                    source="Google Places API",
                    source_type="google_places",
                    verified_at=datetime.now(timezone.utc),
                    confidence=0.95,
                    is_real_time=True,
                )
                return vr, log

            except Exception as e:
                latency = int((time.time() - t0) * 1000)
                logger.error(
                    f"PlacesTool hours error (by place_id) [{type(e).__name__}] "
                    f"for '{place_name}' ({google_place_id}): {e}"
                )
                log = ToolCallLog(
                    tool_name="opening_hours",
                    args={"place_name": place_name, "google_place_id": google_place_id},
                    status="error",
                    latency_ms=latency,
                    retrieved_at=utc_now_iso(),
                    error_type=type(e).__name__,
                    error_msg=str(e)[:200],
                )
                vr = VerifiedResult(
                    data={"place_name": place_name, "is_available": False, "weekday_descriptions": []},
                    source="Google Places API (failed)",
                    source_type="google_places",
                    verified_at=datetime.now(timezone.utc),
                    confidence=0.0,
                    is_real_time=True,
                )
                return vr, log

        # Fallback path: text search by name (used when no google_place_id stored)
        cache_key = f"hours:name:{place_name}"
        if cache_key in self._hours_cache:
            evidence = Evidence(
                source_type="google_places",
                source_id=f"cache:{cache_key}",
                retrieved_at=utc_now_iso(),
                note="Cache hit",
            )
            log = ToolCallLog(
                tool_name="opening_hours",
                args={"place_name": place_name},
                status="ok",
                latency_ms=0,
                retrieved_at=utc_now_iso(),
                evidence=evidence,
            )
            vr = VerifiedResult(
                data=self._hours_cache[cache_key],
                source="Google Places API (cache)",
                source_type="google_places",
                verified_at=datetime.now(timezone.utc),
                confidence=0.9,
                is_real_time=True,
            )
            return vr, log

        t0 = time.time()
        try:
            logger.warning(
                f"PlacesTool: no google_place_id for '{place_name}' — "
                f"falling back to text search (less reliable)"
            )
            search_results = await self._fetch_text_search(place_name, "Riyadh Saudi Arabia")
            if not search_results:
                raise ToolBadResponse(f"No results found for '{place_name}' in Riyadh")
            resolved_id = search_results[0]["poi_id"]
            logger.info(f"PlacesTool: resolved place_id for '{place_name}' → {resolved_id}")

            details = await self._fetch_place_details(resolved_id)
            latency = int((time.time() - t0) * 1000)

            roh = details.get("regularOpeningHours", {}) or {}
            weekday_desc = roh.get("weekdayDescriptions", [])
            open_now = roh.get("openNow")

            hours_data = {
                "place_name": place_name,
                "place_id": resolved_id,
                "open_now": open_now,
                "weekday_descriptions": weekday_desc or [],
                "hours_text": " | ".join((weekday_desc or [])[:3]),
                "is_available": len(weekday_desc) > 0,
                "rating": details.get("rating"),
                "user_rating_count": details.get("userRatingCount"),
            }
            self._hours_cache[cache_key] = hours_data
            _PLACES_CACHE[place_name.lower().strip()] = hours_data

            evidence = Evidence(
                source_type="google_places",
                source_id=f"details:{resolved_id}",
                retrieved_at=utc_now_iso(),
                url="https://developers.google.com/maps/documentation/places/web-service/place-details",
            )
            log = ToolCallLog(
                tool_name="opening_hours",
                args={"place_name": place_name, "resolved_place_id": resolved_id},
                status="ok",
                latency_ms=latency,
                retrieved_at=utc_now_iso(),
                evidence=evidence,
            )
            vr = VerifiedResult(
                data=hours_data,
                source="Google Places API",
                source_type="google_places",
                verified_at=datetime.now(timezone.utc),
                confidence=0.85,  # lower confidence: resolved by name, not stored ID
                is_real_time=True,
            )
            return vr, log

        except Exception as e:
            latency = int((time.time() - t0) * 1000)
            logger.error(
                f"PlacesTool hours error (by name) [{type(e).__name__}] for '{place_name}': {e}"
            )
            log = ToolCallLog(
                tool_name="opening_hours",
                args={"place_name": place_name},
                status="error",
                latency_ms=latency,
                retrieved_at=utc_now_iso(),
                error_type=type(e).__name__,
                error_msg=str(e)[:200],
            )
            vr = VerifiedResult(
                data={"place_name": place_name, "is_available": False, "weekday_descriptions": []},
                source="Google Places API (failed)",
                source_type="google_places",
                verified_at=datetime.now(timezone.utc),
                confidence=0.0,
                is_real_time=True,
            )
            return vr, log

    # ─────────────────────────── HTTP Calls ─────────────────────────────────────

    async def _fetch_text_search(self, query: str, city: str) -> List[Dict]:
        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": self.api_key,
            "X-Goog-FieldMask": (
                "places.id,places.displayName,places.formattedAddress,places.location,"
                "places.types,places.priceLevel,places.websiteUri,places.googleMapsUri,"
                "places.primaryType,places.rating,places.userRatingCount"
            ),
        }
        body = {
            "textQuery": f"{query} in {city}",
            "languageCode": "en",
            "maxResultCount": 20,
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            r = await client.post(PLACES_TEXT_SEARCH, headers=headers, json=body)
            if r.status_code != 200:
                logger.error(
                    f"Google Places TextSearch HTTP {r.status_code}\n"
                    f"  URL: {PLACES_TEXT_SEARCH}\n"
                    f"  Query: {body.get('textQuery')}\n"
                    f"  Response: {r.text[:600]}"
                )
                raise ToolBadResponse(f"Places TextSearch: {r.status_code} {r.text[:300]}")
            data = r.json()

        out = []
        for p in (data.get("places") or []):
            pid = p.get("id")
            if not pid:
                continue
            loc = p.get("location") or {}
            lat = loc.get("latitude")
            lon = loc.get("longitude")
            if lat is None or lon is None:
                continue

            place_name = (p.get("displayName") or {}).get("text", "Unknown")
            rating = p.get("rating")
            print(f"[RATING] {place_name} → {rating}")
            out.append({
                "poi_id": pid,
                "name": place_name,
                "lat": float(lat),
                "lon": float(lon),
                "types": p.get("types") or [],
                "primary_type": p.get("primaryType"),
                "price_level": p.get("priceLevel"),
                "website": p.get("websiteUri"),
                "google_maps_url": p.get("googleMapsUri") or GOOGLE_MAPS_PLACE_URL.format(place_id=pid),
                "formatted_address": p.get("formattedAddress"),
                "rating": rating,
                "user_rating_count": p.get("userRatingCount"),
            })
        return out

    async def _fetch_place_details(self, place_id: str) -> Dict:
        headers = {
            "X-Goog-Api-Key": self.api_key,
            "X-Goog-FieldMask": (
                "id,displayName,formattedAddress,location,types,priceLevel,"
                "websiteUri,googleMapsUri,regularOpeningHours,"
                "primaryType,primaryTypeDisplayName,rating,userRatingCount"
            ),
        }
        url = PLACES_DETAILS.format(place_id=place_id)
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            r = await client.get(url, headers=headers)
            if r.status_code != 200:
                logger.error(
                    f"Google Places Details HTTP {r.status_code}\n"
                    f"  URL: {url}\n"
                    f"  place_id: {place_id}\n"
                    f"  Response: {r.text[:600]}"
                )
                raise ToolBadResponse(f"Places Details: {r.status_code} {r.text[:300]}")
            return r.json()

    def result_to_candidates(self, places_list: List[Dict]) -> List[CandidatePOI]:
        """Convert raw Google Places results to CandidatePOI objects."""
        candidates = []
        for p in places_list:
            types = set(p.get("types") or [])
            is_outdoor = bool({"park", "campground", "natural_feature"} & types)
            kid_friendly = False if {"bar", "night_club", "casino"} & types else None
            price_level_raw = p.get("price_level")
            price_level = None
            if isinstance(price_level_raw, int):
                price_level = price_level_raw
            elif isinstance(price_level_raw, str):
                mapping = {
                    "PRICE_LEVEL_FREE": 0,
                    "PRICE_LEVEL_INEXPENSIVE": 1,
                    "PRICE_LEVEL_MODERATE": 2,
                    "PRICE_LEVEL_EXPENSIVE": 3,
                    "PRICE_LEVEL_VERY_EXPENSIVE": 4,
                }
                price_level = mapping.get(price_level_raw)

            raw_rating = p.get("rating")
            google_rating = float(raw_rating) if raw_rating is not None else None
            candidates.append(
                CandidatePOI(
                    poi_id=p["poi_id"],
                    name=p["name"],
                    lat=p["lat"],
                    lon=p["lon"],
                    category=self._infer_category(types),
                    is_outdoor=is_outdoor,
                    kid_friendly=kid_friendly,
                    price_level=price_level,
                    website=p.get("website"),
                    google_maps_url=p.get("google_maps_url"),
                    source="google_places",
                    google_rating=google_rating,
                )
            )
        return candidates

    @staticmethod
    def _infer_category(types: set) -> str:
        if "museum" in types or "tourist_attraction" in types:
            return "culture"
        if "restaurant" in types:
            return "restaurants"
        if "cafe" in types:
            return "cafes"
        if "shopping_mall" in types or "store" in types:
            return "shopping"
        if "park" in types or "campground" in types:
            return "outdoor"
        if "amusement_park" in types:
            return "entertainment"
        return "other"
