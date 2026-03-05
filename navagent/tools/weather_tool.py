"""
OpenWeatherMap tool — real-time weather for Riyadh.
Uses the 5-day/3-hour forecast API (free tier).
Returns a VerifiedResult with temperature, humidity, outdoor suitability.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Tuple

import httpx

from navagent.core.errors import ToolBadResponse
from navagent.core.models import Evidence, ToolCallLog, VerifiedResult
from navagent.core.timeutil import utc_now_iso

logger = logging.getLogger("navagent.tools.weather")

OPENWEATHER_FORECAST_URL = "https://api.openweathermap.org/data/2.5/forecast"
OPENWEATHER_CURRENT_URL = "https://api.openweathermap.org/data/2.5/weather"

# Riyadh centre as fallback coordinates
RIYADH_LAT = 24.7136
RIYADH_LON = 46.6753


class WeatherTool:
    def __init__(self, api_key: str, timeout_s: float = 20.0):
        self.api_key = api_key
        self.timeout = timeout_s
        self._cache: Dict[str, Any] = {}

    async def get_weather(
        self, lat: float = RIYADH_LAT, lon: float = RIYADH_LON, date: str | None = None
    ) -> Tuple[VerifiedResult, ToolCallLog]:
        """
        Fetch weather for Riyadh on the given date.
        Returns (VerifiedResult, ToolCallLog).
        """
        cache_key = f"weather:{date}:{round(lat, 3)}:{round(lon, 3)}"
        if cache_key in self._cache:
            cached = self._cache[cache_key]
            evidence = Evidence(
                source_type="openweather",
                source_id=f"cache:{cache_key}",
                retrieved_at=utc_now_iso(),
                url="https://openweathermap.org",
                note="Cache hit",
            )
            log = ToolCallLog(
                tool_name="weather",
                args={"lat": lat, "lon": lon, "date": date},
                status="ok",
                latency_ms=0,
                retrieved_at=utc_now_iso(),
                evidence=evidence,
            )
            vr = VerifiedResult(
                data=cached,
                source="OpenWeatherMap (cache)",
                source_type="openweather",
                verified_at=datetime.now(timezone.utc),
                confidence=0.9,
                is_real_time=True,
            )
            return vr, log

        import time
        start = time.time()
        try:
            data = await self._fetch_forecast(lat, lon, date)
            latency = int((time.time() - start) * 1000)
            self._cache[cache_key] = data

            evidence = Evidence(
                source_type="openweather",
                source_id=f"forecast:{date}:{round(lat,3)},{round(lon,3)}",
                retrieved_at=utc_now_iso(),
                url="https://openweathermap.org/api",
                note="5-day / 3-hour forecast",
            )
            log = ToolCallLog(
                tool_name="weather",
                args={"lat": lat, "lon": lon, "date": date},
                status="ok",
                latency_ms=latency,
                retrieved_at=utc_now_iso(),
                evidence=evidence,
            )
            vr = VerifiedResult(
                data=data,
                source="OpenWeatherMap",
                source_type="openweather",
                verified_at=datetime.now(timezone.utc),
                confidence=0.95,
                is_real_time=True,
            )
            return vr, log

        except Exception as e:
            latency = int((time.time() - start) * 1000)
            logger.error(f"WeatherTool error: {e}")
            log = ToolCallLog(
                tool_name="weather",
                args={"lat": lat, "lon": lon, "date": date},
                status="error",
                latency_ms=latency,
                retrieved_at=utc_now_iso(),
                error_type=type(e).__name__,
                error_msg=str(e)[:200],
            )
            # Return a safe fallback — Riyadh weather in summer is typically hot
            fallback = {
                "date": date,
                "summary": "بيانات الطقس غير متوفرة حالياً",
                "summary_en": "Weather data unavailable",
                "outdoor_ok": True,
                "temp_c": None,
                "humidity": None,
                "condition": "unknown",
                "wind_kmh": None,
                "uv_index": None,
                "is_fallback": True,
            }
            vr = VerifiedResult(
                data=fallback,
                source="OpenWeatherMap (fallback)",
                source_type="openweather",
                verified_at=datetime.now(timezone.utc),
                confidence=0.3,
                is_real_time=False,
            )
            return vr, log

    async def _fetch_forecast(self, lat: float, lon: float, date: str | None) -> Dict:
        params = {
            "lat": lat,
            "lon": lon,
            "appid": self.api_key,
            "units": "metric",
            "lang": "ar",
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            r = await client.get(OPENWEATHER_FORECAST_URL, params=params)
            if r.status_code != 200:
                raise ToolBadResponse(f"OpenWeather forecast: {r.status_code} {r.text[:200]}")
            raw = r.json()

        forecasts = raw.get("list", [])
        if not forecasts:
            raise ToolBadResponse("OpenWeather forecast: empty list")

        # Find forecast closest to the requested date
        target_dt = datetime.now(timezone.utc)
        if date:
            try:
                target_dt = datetime.fromisoformat(date.replace("Z", "+00:00"))
                if target_dt.tzinfo is None:
                    target_dt = target_dt.replace(tzinfo=timezone.utc)
            except ValueError:
                pass

        closest = min(
            forecasts,
            key=lambda f: abs(datetime.fromtimestamp(f["dt"], tz=timezone.utc) - target_dt),
        )

        weather_info = closest.get("weather", [{}])[0]
        main_data = closest.get("main", {})
        wind_data = closest.get("wind", {})
        pop = closest.get("pop", 0)  # probability of precipitation

        temp_c = main_data.get("temp")
        humidity = main_data.get("humidity")
        condition = weather_info.get("main", "Clear")
        description = weather_info.get("description", "")
        wind_ms = wind_data.get("speed", 0)
        wind_kmh = round(wind_ms * 3.6, 1) if wind_ms else None

        # Outdoor suitability logic for Riyadh
        outdoor_ok = True
        outdoor_notes = []
        if temp_c is not None and temp_c > 42:
            outdoor_ok = False
            outdoor_notes.append(f"حرارة شديدة ({temp_c:.0f}°C)")
        if condition.lower() in {"thunderstorm", "rain", "drizzle", "snow"}:
            outdoor_ok = False
            outdoor_notes.append("هطول مطر متوقع")
        if pop >= 0.6:
            outdoor_ok = False
            outdoor_notes.append("احتمال هطول مطر مرتفع")
        if wind_kmh and wind_kmh > 50:
            outdoor_notes.append("رياح قوية")

        # Arabic condition mapping
        condition_ar = {
            "Clear": "صافٍ ومشمس",
            "Clouds": "غائم جزئياً",
            "Rain": "ممطر",
            "Drizzle": "رذاذ خفيف",
            "Thunderstorm": "عواصف رعدية",
            "Snow": "ثلوج",
            "Mist": "ضبابي",
            "Fog": "ضبابي",
            "Haze": "ضباب دخاني",
            "Dust": "عاصفة رملية",
            "Sand": "عاصفة رملية",
        }.get(condition, condition)

        temp_str = f"{temp_c:.0f}°C" if temp_c is not None else "—"
        summary_ar = f"{condition_ar}، {temp_str}"
        if outdoor_notes:
            summary_ar += " — " + "، ".join(outdoor_notes)

        return {
            "date": date,
            "summary": summary_ar,
            "summary_en": f"{condition}: {description}, {temp_str}",
            "outdoor_ok": outdoor_ok,
            "temp_c": temp_c,
            "humidity": humidity,
            "condition": condition,
            "condition_ar": condition_ar,
            "wind_kmh": wind_kmh,
            "pop": pop,
            "outdoor_notes": outdoor_notes,
            "is_fallback": False,
        }
