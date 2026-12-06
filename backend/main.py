"""WeatherGPT FastAPI application.

Existing endpoints keep their original response shapes. The chat endpoint is
extended (additively) with intent + structured decision-support fields and
graceful degradation when the weather service or LLM is unavailable.
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

import assistant
from config import GEOCODING_URL, OPEN_METEO_BASE_URL
from schemas import ChatRequest, ChatResponse
from weather_service import (
    condition_for,
    fetch_open_meteo,
    fetch_weather_bundle,
)

app = FastAPI(title="WeatherGPT API", version="2.0.0")

# CORS for local Vite development
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Root & Health ---

@app.get("/", tags=["root"])
async def read_root():
    return {"message": "Welcome to WeatherGPT API"}


@app.get("/health", tags=["health"])
async def health_check():
    return {"status": "healthy"}


# --- Geocoding / Location Search ---

@app.get("/api/weather/search", tags=["weather"])
async def search_location(q: str = Query("", max_length=120)):
    """Search for a location using Open-Meteo Geocoding API."""
    if not q or len(q.strip()) < 2:
        raise HTTPException(
            status_code=400,
            detail="Please provide a search query with at least 2 characters",
        )

    params = {
        "name": q.strip(),
        "count": 6,
        "language": "en",
        "format": "json",
    }

    data = await fetch_open_meteo(GEOCODING_URL, params)

    if not data.get("results"):
        raise HTTPException(status_code=404, detail="Location not found")

    results = []
    for place in data["results"]:
        name = place.get("name", "") or ""
        admin1 = place.get("admin1", "") or ""  # state / region
        country = place.get("country", "") or ""
        parts = [part for part in [name, admin1, country] if part]
        results.append(
            {
                "name": name,
                "city": admin1,
                "state": admin1,
                "country": country,
                "latitude": place.get("latitude"),
                "longitude": place.get("longitude"),
                "display_name": ", ".join(parts) if parts else name,
            }
        )

    return {"query": q, "results": results}


# --- Current Weather ---

@app.get("/api/weather/current", tags=["weather"])
async def get_current_weather(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    name: str = Query("", max_length=200),
):
    """Get current weather for a latitude/longitude coordinate."""
    bundle = await fetch_weather_bundle(lat, lon, name=name, hours=2, days=1)
    current = bundle.get("current") or {}
    daily = bundle.get("daily") or []
    today = daily[0] if daily else {}

    return {
        "latitude": lat,
        "longitude": lon,
        "location": name or f"{lat:.4f}, {lon:.4f}",
        "temperature": current.get("temperature"),
        "feels_like": current.get("feels_like"),
        "condition": current.get("condition") or "Unknown",
        "weathercode": current.get("weathercode"),
        "is_day": current.get("is_day"),
        "humidity": current.get("humidity"),
        "wind_speed": current.get("wind_speed"),
        "visibility": current.get("visibility"),
        "uv_index": current.get("uv_index"),
        "precipitation": current.get("precipitation"),
        "sunrise": today.get("sunrise"),
        "sunset": today.get("sunset"),
        "time": current.get("time"),
    }


# --- Hourly Forecast ---

@app.get("/api/weather/hourly", tags=["weather"])
async def get_hourly_forecast(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    hours: int = Query(24, ge=1, le=48),
):
    """Get hourly forecast for a latitude/longitude coordinate."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": (
            "temperature_2m,weathercode,relativehumidity_2m,"
            "apparent_temperature,precipitation_probability"
        ),
        "timezone": "auto",
        "forecast_hours": hours,
    }

    data = await fetch_open_meteo(f"{OPEN_METEO_BASE_URL}/forecast", params)

    hours_data = data.get("hourly") or {}
    times = hours_data.get("time") or []
    temperatures = hours_data.get("temperature_2m") or []
    weathercodes = hours_data.get("weathercode") or []
    humidities = hours_data.get("relativehumidity_2m") or []
    precipitations = hours_data.get("precipitation_probability") or []

    limit = min(hours, len(times))
    forecast = []
    for i in range(limit):
        code = weathercodes[i] if i < len(weathercodes) else None
        forecast.append(
            {
                "time": times[i],
                "temperature": temperatures[i] if i < len(temperatures) else None,
                "condition": condition_for(code),
                "weathercode": code,
                "humidity": humidities[i] if i < len(humidities) else None,
                "precipitation_chance": (
                    precipitations[i] if i < len(precipitations) else None
                ),
            }
        )

    return {"latitude": lat, "longitude": lon, "forecast": forecast}


# --- 7-Day Daily Forecast ---

@app.get("/api/weather/daily", tags=["weather"])
async def get_daily_forecast(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
):
    """Get 7-day daily forecast for a latitude/longitude coordinate."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "daily": (
            "temperature_2m_max,temperature_2m_min,weathercode,"
            "precipitation_probability_max"
        ),
        "timezone": "auto",
        "forecast_days": 7,
    }

    data = await fetch_open_meteo(f"{OPEN_METEO_BASE_URL}/forecast", params)

    daily_data = data.get("daily") or {}
    dates = daily_data.get("time") or []
    max_temps = daily_data.get("temperature_2m_max") or []
    min_temps = daily_data.get("temperature_2m_min") or []
    weathercodes = daily_data.get("weathercode") or []
    precip_probs = daily_data.get("precipitation_probability_max") or []

    forecast = []
    limit = min(7, len(dates))
    for i in range(limit):
        code = weathercodes[i] if i < len(weathercodes) else None
        forecast.append(
            {
                "date": dates[i],
                "condition": condition_for(code),
                "weathercode": code,
                "min_temp": min_temps[i] if i < len(min_temps) else None,
                "max_temp": max_temps[i] if i < len(max_temps) else None,
                "precipitation_chance": (
                    precip_probs[i] if i < len(precip_probs) else None
                ),
            }
        )

    return {"latitude": lat, "longitude": lon, "forecast": forecast}


# --- AI Chat Endpoint ---

@app.post("/api/chat", response_model=ChatResponse, tags=["chat"])
async def chat(request: ChatRequest):
    """Weather decision assistant endpoint backed by deterministic analysis + Groq.

    The response keeps the original ``response`` and ``context`` fields and adds
    ``intent``, ``structured``, ``degraded`` and follow-up information. If Groq
    is unavailable, a grounded deterministic answer is returned instead of an
    error (``degraded: true``).
    """
    try:
        return await assistant.analyze_chat(request)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - do not leak internals/secrets
        print(f"Unexpected chat error: {exc}")
        raise HTTPException(
            status_code=500,
            detail="The assistant could not complete this request. Please try again.",
        )
