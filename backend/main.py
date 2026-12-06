from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import httpx
import os
from datetime import date as date_cls
from typing import List
from pydantic import BaseModel, Field
from dotenv import load_dotenv

# Load environment variables from backend/.env BEFORE reading them
load_dotenv()

# Configuration
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
# Model available to this key. Llama 3.3 models are no longer exposed on Groq;
# gpt-oss-120b is the current high-quality default.
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

app = FastAPI(title="WeatherGPT API")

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

# Open-Meteo configuration
OPEN_METEO_BASE_URL = "https://api.open-meteo.com/v1"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"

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


def condition_for(code):
    try:
        return WEATHERCODE_MAP.get(int(code), "Unknown")
    except (TypeError, ValueError):
        return "Unknown"


async def fetch_open_meteo(url: str, params: dict) -> dict:
    """Fetch from Open-Meteo API with timeout and error handling."""
    async with httpx.AsyncClient(timeout=15.0) as client:
        try:
            response = await client.get(url, params=params)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                raise HTTPException(status_code=404, detail="Location not found")
            raise HTTPException(status_code=502, detail="Weather service error")
        except httpx.RequestError:
            raise HTTPException(status_code=504, detail="Weather service timeout")


def _current_hour_index(hourly_times, current_time) -> int:
    """Find the index in the hourly arrays that matches the current hour."""
    if not hourly_times or not current_time:
        return 0
    current_hour = str(current_time)[:13]  # e.g. "2026-12-05T23"
    for i, t in enumerate(hourly_times):
        if str(t)[:13] == current_hour:
            return i
    return 0


def _at(arr, idx, default=None):
    """Safely read arr[idx]."""
    try:
        if arr is None:
            return default
        return arr[idx]
    except (IndexError, TypeError):
        return default


# --- Models ---

class ChatMessage(BaseModel):
    role: str = Field(description="Role: 'system', 'user', or 'assistant'")
    content: str = Field(description="The message content")


class ChatRequest(BaseModel):
    message: str = Field(description="User's current question")
    location_name: str = Field(default="", description="Selected city/location name")
    latitude: float = Field(default=0.0, description="Latitude coordinate")
    longitude: float = Field(default=0.0, description="Longitude coordinate")
    history: List[ChatMessage] = Field(
        default_factory=list, description="Optional conversation history"
    )


class ChatResponse(BaseModel):
    response: str = Field(description="AI-generated weather assistant response")
    context: dict = Field(description="Weather context used for the response")


# --- Root & Health ---

@app.get("/", tags=["root"])
async def read_root():
    return {"message": "Welcome to WeatherGPT API"}


@app.get("/health", tags=["health"])
async def health_check():
    return {"status": "healthy"}


# --- Geocoding / Location Search ---

@app.get("/api/weather/search", tags=["weather"])
async def search_location(q: str = ""):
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
        admin1 = place.get("admin1", "") or ""   # state / region
        country = place.get("country", "") or ""
        parts = [p for p in [name, admin1, country] if p]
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
async def get_current_weather(lat: float, lon: float, name: str = ""):
    """Get current weather for a latitude/longitude coordinate."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "current_weather": "true",
        "hourly": (
            "temperature_2m,weathercode,relativehumidity_2m,windspeed_10m,"
            "visibility,uv_index,precipitation,apparent_temperature"
        ),
        "daily": "sunrise,sunset",
        "timezone": "auto",
    }

    data = await fetch_open_meteo(f"{OPEN_METEO_BASE_URL}/forecast", params)

    if not data or "current_weather" not in data:
        raise HTTPException(status_code=502, detail="Failed to fetch current weather")

    current = data.get("current_weather") or {}
    hourly = data.get("hourly") or {}
    daily = data.get("daily") or {}

    idx = _current_hour_index(hourly.get("time"), current.get("time"))
    weathercode = current.get("weathercode")

    return {
        "latitude": lat,
        "longitude": lon,
        "location": name or f"{lat:.4f}, {lon:.4f}",
        "temperature": current.get("temperature"),
        "feels_like": _at(hourly.get("apparent_temperature"), idx),
        "condition": condition_for(weathercode),
        "weathercode": weathercode,
        "is_day": current.get("is_day"),
        "humidity": _at(hourly.get("relativehumidity_2m"), idx),
        "wind_speed": _at(hourly.get("windspeed_10m"), idx),
        "visibility": _at(hourly.get("visibility"), idx),
        "uv_index": _at(hourly.get("uv_index"), idx),
        "precipitation": _at(hourly.get("precipitation"), idx),
        "sunrise": _at(daily.get("sunrise"), 0),
        "sunset": _at(daily.get("sunset"), 0),
        "time": current.get("time"),
    }


# --- Hourly Forecast ---

@app.get("/api/weather/hourly", tags=["weather"])
async def get_hourly_forecast(lat: float, lon: float, hours: int = 24):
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
        code = _at(weathercodes, i)
        forecast.append(
            {
                "time": times[i],
                "temperature": _at(temperatures, i),
                "condition": condition_for(code),
                "weathercode": code,
                "humidity": _at(humidities, i),
                "precipitation_chance": _at(precipitations, i),
            }
        )

    return {"latitude": lat, "longitude": lon, "forecast": forecast}


# --- 7-Day Daily Forecast ---

@app.get("/api/weather/daily", tags=["weather"])
async def get_daily_forecast(lat: float, lon: float):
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
        code = _at(weathercodes, i)
        forecast.append(
            {
                "date": dates[i],
                "condition": condition_for(code),
                "weathercode": code,
                "min_temp": _at(min_temps, i),
                "max_temp": _at(max_temps, i),
                "precipitation_chance": _at(precip_probs, i),
            }
        )

    return {"latitude": lat, "longitude": lon, "forecast": forecast}


# --- AI Chat Endpoint ---

@app.post("/api/chat", tags=["chat"])
async def chat(request: ChatRequest):
    """AI Weather Assistant endpoint backed by Groq."""
    if not GROQ_API_KEY:
        raise HTTPException(
            status_code=500,
            detail="Groq API key not configured. Please set GROQ_API_KEY in backend/.env.",
        )

    lat = request.latitude
    lon = request.longitude
    weather_parts = []

    if lat != 0.0 and lon != 0.0:
        try:
            params = {
                "latitude": lat,
                "longitude": lon,
                "current_weather": "true",
                "hourly": (
                    "temperature_2m,weathercode,relativehumidity_2m,"
                    "windspeed_10m,visibility,uv_index,apparent_temperature"
                ),
                "daily": "temperature_2m_max,temperature_2m_min,weathercode,precipitation_probability_max",
                "timezone": "auto",
                "forecast_days": 7,
            }
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"{OPEN_METEO_BASE_URL}/forecast", params=params)
                resp.raise_for_status()
                wdata = resp.json()
        except Exception as e:  # noqa: BLE001
            wdata = None
            print(f"Weather API error for chat context: {e}")
    else:
        wdata = None

    if wdata and "current_weather" in wdata:
        current = wdata.get("current_weather") or {}
        hourly = wdata.get("hourly") or {}
        daily = wdata.get("daily") or {}
        idx = _current_hour_index(hourly.get("time"), current.get("time"))

        weather_parts.append(f"- Current condition: {condition_for(current.get('weathercode'))}")
        if current.get("temperature") is not None:
            weather_parts.append(f"- Temperature: {current.get('temperature')}°C")
        feels = _at(hourly.get("apparent_temperature"), idx)
        if feels is not None:
            weather_parts.append(f"- Feels like: {feels}°C")
        humidity = _at(hourly.get("relativehumidity_2m"), idx)
        if humidity is not None:
            weather_parts.append(f"- Humidity: {humidity}%")
        wind = _at(hourly.get("windspeed_10m"), idx)
        if wind is not None:
            weather_parts.append(f"- Wind: {wind} km/h")
        uv = _at(hourly.get("uv_index"), idx)
        if uv is not None:
            weather_parts.append(f"- UV index: {uv}")

        highs = daily.get("temperature_2m_max") or []
        lows = daily.get("temperature_2m_min") or []
        codes = daily.get("weathercode") or []
        dates = daily.get("time") or []
        rain_chances = daily.get("precipitation_probability_max") or []

        if current.get("time"):
            weather_parts.append(
                f"- Local time now: {str(current.get('time')).replace('T', ' ')}"
            )
        if highs and lows:
            weather_parts.append("- 7-day outlook (dates are authoritative):")
            for i in range(min(7, len(highs))):
                date_str = _at(dates, i) or ""
                weekday = ""
                if date_str:
                    try:
                        weekday = date_cls.fromisoformat(date_str).strftime("%A")
                    except ValueError:
                        weekday = ""
                day_label = " ".join(p for p in [date_str, weekday] if p) or f"Day {i + 1}"
                rain = _at(rain_chances, i)
                rain_txt = f", rain chance {rain}%" if rain is not None else ""
                weather_parts.append(
                    f"  * {day_label}: {condition_for(_at(codes, i))}, "
                    f"low {_at(lows, i)}°C, high {_at(highs, i)}°C{rain_txt}"
                )

    location_label = request.location_name or (
        f"{lat:.2f}, {lon:.2f}" if lat and lon else "the selected location"
    )

    system_prompt = (
        "You are a helpful weather assistant. Answer the user's question using ONLY "
        "the supplied weather data for the given location. Rules:\n"
        "1. Never invent weather conditions, temperatures, or forecasts.\n"
        "2. If the required information is not present, say so clearly.\n"
        "3. Keep answers conversational, friendly and concise (2-4 sentences).\n"
        "4. Quote the location by name when relevant.\n"
        "5. Use metric units (°C, km/h).\n"
        "6. When the user says 'today', 'tomorrow', 'this weekend', map it to the "
        "dated entries in the 7-day outlook rather than guessing.\n"
        "7. If asked something unrelated to weather, politely steer back to weather."
    )

    weather_context = (
        f"Weather data for {location_label}:\n" + "\n".join(weather_parts)
        if weather_parts
        else f"No live weather data is available for {location_label}."
    )

    messages_payload = [{"role": "system", "content": system_prompt}]
    for msg in request.history:
        if msg.role in ("user", "assistant"):
            messages_payload.append({"role": msg.role, "content": msg.content})
    messages_payload.append(
        {"role": "user", "content": f"{weather_context}\n\nUser question: {request.message}"}
    )

    try:
        from groq import Groq

        client = Groq(api_key=GROQ_API_KEY)
        completion = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=messages_payload,
            temperature=0.5,
            max_tokens=400,
        )
        ai_response = (completion.choices[0].message.content or "").strip()
        return ChatResponse(
            response=ai_response,
            context={
                "latitude": lat,
                "longitude": lon,
                "location_name": location_label,
                "model": GROQ_MODEL,
            },
        )
    except Exception as e:  # noqa: BLE001
        # Map common Groq failures to useful HTTP errors without leaking secrets
        msg = str(e)
        status = 502
        if "api_key" in msg.lower() or "authentication" in msg.lower() or "401" in msg:
            status = 500
        elif "rate limit" in msg.lower() or "429" in msg:
            status = 503
        raise HTTPException(status_code=status, detail=f"Groq request failed: {msg}")
