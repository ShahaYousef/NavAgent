"""
Google Maps Distance Matrix tool.
Computes real travel times and distances between stops.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import httpx

from navagent.core.errors import ToolBadResponse
from navagent.core.models import Evidence, ToolCallLog, VerifiedResult
from navagent.core.timeutil import utc_now_iso

logger = logging.getLogger("navagent.tools.maps")

DISTANCE_MATRIX_URL = "https://maps.googleapis.com/maps/api/distancematrix/json"

MODE_MAP = {
    "car": "driving",
    "uber": "driving",
    "walk": "walking",
    "metro": "transit",
    "agent_decides": "driving",
}


class MapsDistanceTool:
    def __init__(self, api_key: str, timeout_s: float = 20.0):
        self.api_key = api_key
        self.timeout = timeout_s
        self._cache: Dict[str, Dict] = {}

    async def get_distance(
        self,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
        mode: str = "car",
    ) -> Tuple[VerifiedResult, ToolCallLog]:
        """
        Get travel time and distance between two coordinate pairs.
        Returns (VerifiedResult, ToolCallLog).
        """
        g_mode = MODE_MAP.get(mode, "driving")
        cache_key = f"dist:{g_mode}:{origin_lat:.5f},{origin_lon:.5f}:{dest_lat:.5f},{dest_lon:.5f}"

        if cache_key in self._cache:
            evidence = Evidence(
                source_type="google_distance_matrix",
                source_id=f"cache:{cache_key}",
                retrieved_at=utc_now_iso(),
                url="https://maps.googleapis.com",
                note="Cache hit",
            )
            log = ToolCallLog(
                tool_name="distance_matrix",
                args={"origin": (origin_lat, origin_lon), "dest": (dest_lat, dest_lon), "mode": mode},
                status="ok",
                latency_ms=0,
                retrieved_at=utc_now_iso(),
                evidence=evidence,
            )
            vr = VerifiedResult(
                data=self._cache[cache_key],
                source="Google Maps Distance Matrix (cache)",
                source_type="google_distance_matrix",
                verified_at=datetime.now(timezone.utc),
                confidence=0.9,
                is_real_time=True,
            )
            return vr, log

        t0 = time.time()
        try:
            result = await self._fetch_distance(origin_lat, origin_lon, dest_lat, dest_lon, g_mode)
            latency = int((time.time() - t0) * 1000)
            self._cache[cache_key] = result

            evidence = Evidence(
                source_type="google_distance_matrix",
                source_id=f"dm:{g_mode}:({origin_lat:.4f},{origin_lon:.4f})->({dest_lat:.4f},{dest_lon:.4f})",
                retrieved_at=utc_now_iso(),
                url="https://developers.google.com/maps/documentation/distance-matrix",
                note=None,
            )
            log = ToolCallLog(
                tool_name="distance_matrix",
                args={"origin": (origin_lat, origin_lon), "dest": (dest_lat, dest_lon), "mode": mode},
                status="ok",
                latency_ms=latency,
                retrieved_at=utc_now_iso(),
                evidence=evidence,
            )
            vr = VerifiedResult(
                data=result,
                source="Google Maps Distance Matrix",
                source_type="google_distance_matrix",
                verified_at=datetime.now(timezone.utc),
                confidence=0.95,
                is_real_time=True,
            )
            return vr, log

        except Exception as e:
            latency = int((time.time() - t0) * 1000)
            logger.error(f"MapsDistanceTool error: {e}")
            log = ToolCallLog(
                tool_name="distance_matrix",
                args={"origin": (origin_lat, origin_lon), "dest": (dest_lat, dest_lon), "mode": mode},
                status="error",
                latency_ms=latency,
                retrieved_at=utc_now_iso(),
                error_type=type(e).__name__,
                error_msg=str(e)[:200],
            )
            # Estimate based on Euclidean distance
            import math
            dlat = dest_lat - origin_lat
            dlon = dest_lon - origin_lon
            dist_km = math.sqrt(dlat**2 + dlon**2) * 111.0  # rough km
            est_min = int(dist_km / 30 * 60)  # assume 30 km/h in city
            fallback = {
                "distance_km": round(dist_km, 2),
                "minutes": max(5, est_min),
                "is_estimate": True,
            }
            vr = VerifiedResult(
                data=fallback,
                source="Google Maps (تقدير — غير متحقق)",
                source_type="google_distance_matrix",
                verified_at=datetime.now(timezone.utc),
                confidence=0.3,
                is_real_time=False,
            )
            return vr, log

    async def _fetch_distance(
        self, olat: float, olon: float, dlat: float, dlon: float, mode: str
    ) -> Dict:
        params = {
            "origins": f"{olat},{olon}",
            "destinations": f"{dlat},{dlon}",
            "mode": mode,
            "language": "ar",
            "key": self.api_key,
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            r = await client.get(DISTANCE_MATRIX_URL, params=params)
            if r.status_code != 200:
                raise ToolBadResponse(f"Distance Matrix: {r.status_code} {r.text[:200]}")
            data = r.json()

        rows = data.get("rows", [])
        if not rows:
            raise ToolBadResponse("Distance Matrix: empty rows")
        el = rows[0].get("elements", [])
        if not el:
            raise ToolBadResponse("Distance Matrix: empty elements")
        el = el[0]
        if el.get("status") != "OK":
            raise ToolBadResponse(f"Distance Matrix element status: {el.get('status')}")

        dist_m = el["distance"]["value"]
        dur_s = el["duration"]["value"]
        dist_text = el["distance"]["text"]
        dur_text = el["duration"]["text"]

        return {
            "distance_km": round(dist_m / 1000, 2),
            "minutes": max(1, int(dur_s / 60)),
            "distance_text": dist_text,
            "duration_text": dur_text,
            "mode": mode,
            "is_estimate": False,
        }

    async def compute_route_summary(
        self,
        waypoints: List[Tuple[float, float]],
        mode: str = "car",
    ) -> Dict:
        """
        Compute total distance and time for a sequence of waypoints.
        Returns aggregated stats.
        """
        if len(waypoints) < 2:
            return {"total_km": 0.0, "total_minutes": 0, "legs": []}

        legs = []
        total_km = 0.0
        total_min = 0

        for i in range(len(waypoints) - 1):
            orig = waypoints[i]
            dest = waypoints[i + 1]
            vr, _ = await self.get_distance(orig[0], orig[1], dest[0], dest[1], mode)
            leg_data = vr.data
            legs.append(leg_data)
            total_km += leg_data.get("distance_km", 0)
            total_min += leg_data.get("minutes", 0)

        return {
            "total_km": round(total_km, 2),
            "total_minutes": total_min,
            "legs": legs,
        }
