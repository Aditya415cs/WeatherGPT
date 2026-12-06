"""Shared pytest fixtures for the WeatherGPT backend tests.

The tests never call Open-Meteo or Groq: weather and LLM calls are patched so
the suite is deterministic, fast and safe to run offline.
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

# Make the backend directory importable when pytest is run from the repo root.
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402


@pytest.fixture()
def client() -> TestClient:
    return TestClient(main.app)


def _make_bundle() -> dict:
    """A realistic 7-day bundle with a thunderstorm/high-wind day on day 3."""
    today = date.today()
    rows = [
        # min, max, rain, rain_prob, gust, code, condition
        (12, 20, 0, 10, 30, 2, "Partly cloudy"),
        (13, 21, 35, 85, 55, 63, "Moderate rain"),
        (11, 19, 60, 95, 80, 95, "Thunderstorm"),
        (10, 18, 5, 40, 35, 61, "Slight rain"),
        (9, 17, 0, 10, 30, 1, "Mainly clear"),
        (8, 16, 0, 5, 25, 0, "Clear sky"),
        (7, 15, 0, 5, 20, 0, "Clear sky"),
    ]

    daily = []
    hourly = []
    for index, (min_t, max_t, rain, prob, gust, code, condition) in enumerate(rows):
        day = today + timedelta(days=index)
        daily.append(
            {
                "date": day.isoformat(),
                "weekday": day.strftime("%A"),
                "weathercode": code,
                "condition": condition,
                "min_temp": min_t,
                "max_temp": max_t,
                "precipitation_sum": rain,
                "precipitation_probability": prob,
                "max_wind": max(5, gust - 10),
                "max_gust": gust,
                "sunrise": f"{day.isoformat()}T07:00",
                "sunset": f"{day.isoformat()}T17:00",
                "uv_index_max": 5,
                "et0": 2.5,
            }
        )
        for hour in range(24):
            hourly.append(
                {
                    "time": f"{day.isoformat()}T{hour:02d}:00",
                    "temperature": (min_t + max_t) / 2,
                    "apparent_temperature": (min_t + max_t) / 2 - 1,
                    "humidity": 65,
                    "wind_speed": max(5, gust - 15),
                    "wind_gust": gust,
                    "visibility": 15000,
                    "uv_index": 0 if hour < 7 or hour > 17 else 5,
                    "precipitation": (rain / 12 if 10 <= hour <= 16 else 0),
                    "precipitation_probability": prob,
                    "weathercode": code,
                    "condition": condition,
                    "soil_moisture": 0.18,
                    "soil_temperature": 15,
                }
            )

    return {
        "location": "Testville",
        "latitude": 10.0,
        "longitude": 20.0,
        "timezone": "UTC",
        "fetched_at": f"{today.isoformat()}T00:00:00Z",
        "current": {
            "time": f"{today.isoformat()}T12:00",
            "temperature": 18,
            "feels_like": 17,
            "condition": "Partly cloudy",
            "weathercode": 2,
            "is_day": 1,
            "humidity": 65,
            "wind_speed": 12,
            "wind_gust": 25,
            "visibility": 15000,
            "uv_index": 4,
            "precipitation": 0,
            "precipitation_probability": 10,
            "soil_moisture": 0.18,
            "soil_temperature": 15,
        },
        "hourly": hourly,
        "daily": daily,
    }


@pytest.fixture()
def sample_bundle() -> dict:
    return _make_bundle()


@pytest.fixture()
def patch_success(monkeypatch, sample_bundle):
    """Patch the weather fetch and LLM narration with deterministic stubs."""
    import assistant

    async def fake_weather(*args, **kwargs):
        return sample_bundle

    async def fake_llm(system_prompt, messages):
        return "Stub narrative grounded in the supplied analysis."

    monkeypatch.setattr(assistant, "fetch_weather_bundle", fake_weather)
    monkeypatch.setattr(assistant, "call_llm", fake_llm)
    return {"weather": fake_weather, "llm": fake_llm}
