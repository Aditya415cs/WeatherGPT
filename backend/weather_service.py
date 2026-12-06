"""Shared Open-Meteo weather service.

This module centralises the HTTP calls and the mapping from Open-Meteo's raw
response to the simplified schema used by the rest of the app. It also provides
a *single-call bundle* (current + hourly + daily) for the decision assistant so
one question does not trigger three separate upstream requests.

A short in-memory TTL cache avoids repeated upstream calls during a chat. The
cache is intentionally process-local and is not a source of truth: every entry
expires quickly and can be cleared in tests.
"""

from __future__ import annotations

import json
import time
from datetime import date as date_cls
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
from fastapi import HTTPException

from config import GEOCODING_URL, OPEN_METEO_BASE_URL, WEATHER_CACHE_TTL

# Shared WMO weathercode -> human readable condition
WEATHERCODE_MAP = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow fall",
    73: "Moderate snow fall",
    75: "Heavy snow fall",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}

THUNDER_CODES = {95, 96, 99}
FOG_CODES = {45, 48}

# (monotonic timestamp, payload)
_CACHE: Dict[str, tuple[float, dict]] = {}
_CACHE_MAX_ENTRIES = 128


def condition_for(code: Any) -> str:
    try:
        return WEATHERCODE_MAP.get(int(code), "Unknown")
    except (TypeError, ValueError):
        return "Unknown"


def clear_cache() -> None:
    """Clear the in-memory response cache (used by tests)."""
    _CACHE.clear()


def _cache_key(url: str, params: dict) -> str:
    return f"{url}?{json.dumps(params, sort_keys=True, default=str)}"


async def fetch_open_meteo(url: str, params: dict) -> dict:
    """Fetch JSON from an Open-Meteo endpoint with timeouts, caching and errors."""
    key = _cache_key(url, params)
    now = time.monotonic()

    if WEATHER_CACHE_TTL > 0:
        cached = _CACHE.get(key)
        if cached and (now - cached[0]) < WEATHER_CACHE_TTL:
            return cached[1]

    async with httpx.AsyncClient(timeout=20.0) as client:
        try:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise HTTPException(status_code=404, detail="Location not found")
            raise HTTPException(
                status_code=502,
                detail=f"Weather service error (upstream {exc.response.status_code})",
            )
        except httpx.RequestError:
            raise HTTPException(status_code=504, detail="Weather service timeout")
        except ValueError:
            raise HTTPException(
                status_code=502, detail="Weather service returned invalid JSON"
            )

    if not isinstance(data, dict):
        raise HTTPException(status_code=502, detail="Weather service returned invalid data")

    if WEATHER_CACHE_TTL > 0:
        if len(_CACHE) >= _CACHE_MAX_ENTRIES:
            # Drop the oldest entry; simple bounded cache.
            oldest = min(_CACHE, key=lambda k: _CACHE[k][0])
            _CACHE.pop(oldest, None)
        _CACHE[key] = (time.monotonic(), data)

    return data


def _at(arr: Optional[list], idx: int, default=None):
    """Safely read arr[idx]."""
    try:
        if arr is None:
            return default
        return arr[idx]
    except (IndexError, TypeError):
        return default


def _current_hour_index(hourly_times, current_time) -> int:
    """Find the index in the hourly arrays that matches the current hour."""
    if not hourly_times or not current_time:
        return 0
    current_hour = str(current_time)[:13]  # e.g. "2026-12-05T23"
    for i, t in enumerate(hourly_times):
        if str(t)[:13] == current_hour:
            return i
    return 0


def _num(value: Any) -> Optional[float]:
    """Best-effort numeric conversion; returns None for missing values."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# Variables requested for the decision assistant. Soil/ET0 values are not
# available for every model/location; they are treated as optional evidence.
BUNDLE_HOURLY_VARS = (
    "temperature_2m,apparent_temperature,relativehumidity_2m,"
    "windspeed_10m,windgusts_10m,visibility,uv_index,precipitation,"
    "precipitation_probability,weathercode,soil_moisture_0_to_7cm,"
    "soil_temperature_0_to_7cm"
)
BUNDLE_DAILY_VARS = (
    "temperature_2m_max,temperature_2m_min,weathercode,precipitation_sum,"
    "precipitation_probability_max,windspeed_10m_max,windgusts_10m_max,"
    "sunrise,sunset,uv_index_max,et0_fao_evapotranspiration"
)


async def fetch_weather_bundle(
    lat: float,
    lon: float,
    name: str = "",
    hours: int = 72,
    days: int = 7,
) -> dict:
    """Fetch current + hourly + daily weather in one upstream request.

    Returns a plain dict with ``current``, ``hourly`` and ``daily`` lists that
    use clear snake_case keys. Raises ``HTTPException`` if no usable data is
    returned; callers that need graceful degradation should catch it.
    """
    days = max(1, min(int(days), 16))
    hours = max(1, min(int(hours), days * 24))

    params = {
        "latitude": lat,
        "longitude": lon,
        "current_weather": "true",
        "hourly": BUNDLE_HOURLY_VARS,
        "daily": BUNDLE_DAILY_VARS,
        "timezone": "auto",
        "forecast_days": days,
    }
    data = await fetch_open_meteo(f"{OPEN_METEO_BASE_URL}/forecast", params)

    current_raw = data.get("current_weather") or {}
    hourly_raw = data.get("hourly") or {}
    daily_raw = data.get("daily") or {}

    h_times = hourly_raw.get("time") or []
    d_dates = daily_raw.get("time") or []

    if not current_raw and not h_times and not d_dates:
        raise HTTPException(
            status_code=502, detail="Weather service returned no forecast data"
        )

    idx = _current_hour_index(h_times, current_raw.get("time"))

    def h(name: str):
        return _at(hourly_raw.get(name), idx)

    current = {
        "time": current_raw.get("time") or _at(h_times, 0),
        "temperature": _num(current_raw.get("temperature")),
        "feels_like": _num(h("apparent_temperature")),
        "condition": condition_for(current_raw.get("weathercode")),
        "weathercode": current_raw.get("weathercode"),
        "is_day": current_raw.get("is_day"),
        "humidity": _num(h("relativehumidity_2m")),
        "wind_speed": _num(h("windspeed_10m")),
        "wind_gust": _num(h("windgusts_10m")),
        "visibility": _num(h("visibility")),
        "uv_index": _num(h("uv_index")),
        "precipitation": _num(h("precipitation")),
        "precipitation_probability": _num(h("precipitation_probability")),
        "soil_moisture": _num(h("soil_moisture_0_to_7cm")),
        "soil_temperature": _num(h("soil_temperature_0_to_7cm")),
    }

    # Some locations/models omit current_weather; fall back to the hourly slot
    # so the assistant still has a current snapshot (without inventing values).
    if current["temperature"] is None and h_times:
        current["temperature"] = _num(_at(hourly_raw.get("temperature_2m"), idx))
        current["condition"] = condition_for(
            _at(hourly_raw.get("weathercode"), idx, current_raw.get("weathercode"))
        )
        current["weathercode"] = _at(
            hourly_raw.get("weathercode"), idx, current_raw.get("weathercode")
        )

    hourly: List[dict] = []
    limit_hours = min(hours, len(h_times))
    for i in range(limit_hours):
        code = _at(hourly_raw.get("weathercode"), i)
        hourly.append(
            {
                "time": h_times[i],
                "temperature": _num(_at(hourly_raw.get("temperature_2m"), i)),
                "apparent_temperature": _num(
                    _at(hourly_raw.get("apparent_temperature"), i)
                ),
                "humidity": _num(_at(hourly_raw.get("relativehumidity_2m"), i)),
                "wind_speed": _num(_at(hourly_raw.get("windspeed_10m"), i)),
                "wind_gust": _num(_at(hourly_raw.get("windgusts_10m"), i)),
                "visibility": _num(_at(hourly_raw.get("visibility"), i)),
                "uv_index": _num(_at(hourly_raw.get("uv_index"), i)),
                "precipitation": _num(_at(hourly_raw.get("precipitation"), i)),
                "precipitation_probability": _num(
                    _at(hourly_raw.get("precipitation_probability"), i)
                ),
                "weathercode": code,
                "condition": condition_for(code),
                "soil_moisture": _num(
                    _at(hourly_raw.get("soil_moisture_0_to_7cm"), i)
                ),
                "soil_temperature": _num(
                    _at(hourly_raw.get("soil_temperature_0_to_7cm"), i)
                ),
            }
        )

    daily: List[dict] = []
    limit_days = min(days, len(d_dates))
    for i in range(limit_days):
        code = _at(daily_raw.get("weathercode"), i)
        date_str = d_dates[i]
        weekday = ""
        try:
            weekday = date_cls.fromisoformat(str(date_str)).strftime("%A")
        except ValueError:
            weekday = ""
        daily.append(
            {
                "date": date_str,
                "weekday": weekday,
                "weathercode": code,
                "condition": condition_for(code),
                "min_temp": _num(_at(daily_raw.get("temperature_2m_min"), i)),
                "max_temp": _num(_at(daily_raw.get("temperature_2m_max"), i)),
                "precipitation_sum": _num(_at(daily_raw.get("precipitation_sum"), i)),
                "precipitation_probability": _num(
                    _at(daily_raw.get("precipitation_probability_max"), i)
                ),
                "max_wind": _num(_at(daily_raw.get("windspeed_10m_max"), i)),
                "max_gust": _num(_at(daily_raw.get("windgusts_10m_max"), i)),
                "sunrise": _at(daily_raw.get("sunrise"), i),
                "sunset": _at(daily_raw.get("sunset"), i),
                "uv_index_max": _num(_at(daily_raw.get("uv_index_max"), i)),
                "et0": _num(_at(daily_raw.get("et0_fao_evapotranspiration"), i)),
            }
        )

    return {
        "location": name or f"{lat:.4f}, {lon:.4f}",
        "latitude": lat,
        "longitude": lon,
        "timezone": data.get("timezone"),
        "utc_offset_seconds": data.get("utc_offset_seconds"),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "units": {
            "temperature": (data.get("hourly_units") or {}).get("temperature_2m", "°C"),
            "wind": (data.get("hourly_units") or {}).get("windspeed_10m", "km/h"),
            "precipitation": (data.get("hourly_units") or {}).get(
                "precipitation", "mm"
            ),
        },
        "current": current,
        "hourly": hourly,
        "daily": daily,
    }


async def geocode_first(name: str) -> Optional[dict]:
    """Resolve a place name to the first Open-Meteo geocoding result."""
    name = (name or "").strip()
    if len(name) < 2:
        return None
    data = await fetch_open_meteo(
        GEOCODING_URL,
        {"name": name, "count": 1, "language": "en", "format": "json"},
    )
    results = data.get("results") or []
    return results[0] if results else None
