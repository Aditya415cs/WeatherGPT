from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import httpx
import os
from typing import Optional, List
from pydantic import BaseModel, Field

# Load environment variables
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "mixtral-8x7b-32768")  # fallback model

app = FastAPI(title="WeatherGPT API")

# CORS for local Vite development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Open-Meteo configuration
OPEN_METEO_BASE_URL = "https://api.open-meteo.com/v1"
GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"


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


# --- Models ---

class ChatMessage(BaseModel):
    role: str = Field(description="Role of the message: 'system', 'user', or 'assistant'")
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
        raise HTTPException(status_code=400, detail="Please provide a search query with at least 2 characters")

    params = {
        "name": q.strip(),
        "count": 5,
        "language": "en",
        "format": "json",
    }

    data = await fetch_open_meteo(GEOCODING_URL, params)

    if not data.get("results"):
        raise HTTPException(status_code=404, detail="Location not found")

    results = []
    for place in data["results"]:
        results.append({
            "name": place.get("name", ""),
            "city": place.get("city", ""),
            "state": place.get("state", ""),
            "country": place.get("country", ""),
            "latitude": place.get("latitude"),
            "longitude": place.get("longitude"),
            "display_name": place.get("display_name", ""),
        })

    return {"query": q, "results": results}


# --- Weather Endpoints (Current, Hourly, Daily) ---

@app.get("/api/weather/current", tags=["weather"])
async def get_current_weather(lat: float, lon: float):
    """Get current weather for a latitude/longitude coordinate."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "current_weather": "true",
        "hourly": "temperature_2m,weathercode,relativehumidity_2m,windspeed_10m,visibility,uv_index,precipitation",
        "timezone": "auto",
    }

    data = await fetch_open_meteo(f"{OPEN_METEO_BASE_URL}/forecast", params)

    if not data or "current_weather" not in data:
        raise HTTPException(status_code=502, detail="Failed to fetch current weather")

    current = data["current_weather"]
    hourly = data.get("hourly", {})

    weathercode = current.get("weathercode", 0)
    condition_map = {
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

    condition = condition_map.get(weathercode, "Unknown")

    return {
        "latitude": lat,
        "longitude": lon,
        "location": f"{lat:.4f}, {lon:.4f}",
        "temperature": current.get("temperature"),
        "feels_like": current.get("temperature"),
        "condition": condition,
        "humidity": hourly.get("relativehumidity_2m")[0] if hourly.get("relativehumidity_2m") else None,
        "wind_speed": hourly.get("windspeed_10m")[0] if hourly.get("windspeed_10m") else None,
        "visibility": hourly.get("visibility")[0] if hourly.get("visibility") else None,
        "uv_index": current.get("uv_index"),
        "precipitation": current.get("precipitation"),
        "time": current.get("time"),
    }


@app.get("/api/weather/hourly", tags=["weather"])
async def get_hourly_forecast(lat: float, lon: float, hours: int = 24):
    """Get hourly forecast for a latitude/longitude coordinate."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": "temperature_2m,weathercode,relativehumidity_2m,precipitation_probability",
        "timezone": "auto",
        "forecast_hours": hours,
    }

    data = await fetch_open_meteo(f"{OPEN_METEO_BASE_URL}/forecast", params)

    weathercode_map = {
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

    hours_data = data.get("hourly", {})
    times = hours_data.get("time", [])
    temperatures = hours_data.get("temperature_2m", [])
    weathercodes = hours_data.get("weathercode", [])
    humidities = hours_data.get("relativehumidity_2m", [])
    precipitations = hours_data.get("precipitation_probability", [])

    limit = min(hours, len(times))
    forecast = []
    for i in range(limit):
        condition = weathercode_map.get(weathercodes[i] if weathercodes else 0, "Unknown")
        forecast.append({
            "time": times[i] if times else f"Hour {i}",
            "temperature": temperatures[i] if temperatures else None,
            "condition": condition,
            "humidity": humidities[i] if humidities else None,
            "precipitation_chance": precipitations[i] if precipitations else None,
        })

    return {
        "latitude": lat,
        "longitude": lon,
        "forecast": forecast,
    }


@app.get("/api/weather/daily", tags=["weather"])
async def get_daily_forecast(lat: float, lon: float):
    """Get 7-day daily forecast for a latitude/longitude coordinate."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "daily": "temperature_2m_max,temperature_2m_min,weathercode,precipitation_probability_max",
        "timezone": "auto",
    }

    data = await fetch_open_meteo(f"{OPEN_METEO_BASE_URL}/forecast", params)

    weathercode_map = {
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

    daily_data = data.get("daily", {})
    dates = daily_data.get("time", [])
    max_temps = daily_data.get("temperature_2m_max", [])
    min_temps = daily_data.get("temperature_2m_min", [])
    weathercodes = daily_data.get("weathercode", [])
    precip_probs = daily_data.get("precipitation_probability_max", [])

    forecast = []
    limit = min(7, len(dates))
    for i in range(limit):
        condition = weathercode_map.get(weathercodes[i] if weathercodes else 0, "Unknown")
        forecast.append({
            "date": dates[i] if dates else f"Day {i}",
            "day_of_week": dates[i].split("-")[2] + "/" + dates[i].split("-")[1] if dates[i] else "N/A",
            "condition": condition,
            "min_temp": min_temps[i] if min_temps else None,
            "max_temp": max_temps[i] if max_temps else None,
            "precipitation_chance": precip_probs[i] if precip_probs else None,
        })

    return {
        "latitude": lat,
        "longitude": lon,
        "forecast": forecast,
    }


# --- AI Chat Endpoint ---

@app.post("/api/chat", tags=["chat"])
async def chat(request: ChatRequest):
    """AI Weather Assistant endpoint.
    
    Accepts a user message, location context, and optional history.
    Fetches relevant weather data from Open-Meteo and passes it to Groq.
    Returns the AI's conversational response.
    """
    # Validate Groq API key
    if not GROQ_API_KEY:
        raise HTTPException(
            status_code=500, 
            detail="Groq API key not configured. Please set GROQ_API_KEY environment variable."
        )

    # Validate coordinates - if lat/lon are 0, try to get from location name
    lat = request.latitude
    lon = request.longitude
    
    # Build weather context from Open-Meteo
    weather_parts = []
    
    if lat != 0.0 and lon != 0.0:
        # Fetch current weather
        try:
            current_params = {
                "latitude": lat,
                "longitude": lon,
                "current_weather": "true",
                "hourly": "temperature_2m,weathercode,relativehumidity_2m,windspeed_10m,visibility,uv_index",
                "timezone": "auto",
            }
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(f"{OPEN_METEO_BASE_URL}/forecast", params=current_params)
                resp.raise_for_status()
                current_data = resp.json()
        except Exception as e:
            current_data = None
            print(f"Weather API error: {e}")
    else:
        current_data = None

    # If we have valid coordinates, extract weather info
    if current_data and "current_weather" in current_data:
        current = current_data["current_weather"]
        weathercode = current.get("weathercode", 0)
        
        condition_map = {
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
        
        condition = condition_map.get(weathercode, "Unknown")
        
        weather_parts.append(f"- Current condition: {condition}")
        temp = current.get("temperature")
        if temp is not None:
            weather_parts.append(f"- Temperature: {temp}°C")
        feels_like = current.get("temperature")
        if feels_like is not None:
            weather_parts.append(f"- Feels like: {feels_like}°C")
        humidity = current_data.get("hourly", {}).get("relativehumidity_2m", [None])[0]
        if humidity is not None:
            weather_parts.append(f"- Humidity: {humidity}%")
        wind = current_data.get("hourly", {}).get("windspeed_10m", [None])[0]
        if wind is not None:
            weather_parts.append(f"- Wind: {wind} km/h")
        uv = current.get("uv_index")
        if uv is not None:
            weather_parts.append(f"- UV Index: {uv}")
        
        # Add forecast summary if available
        # We'll keep it concise - just current conditions
    
    # Build the system prompt + context for Groq
    system_prompt = """You are a helpful weather assistant AI. Answer the user's question using ONLY the supplied weather data. 

Rules:
1. Answer using the supplied weather data only - never invent conditions or forecasts
2. If required weather information is unavailable, clearly state that
3. Keep responses conversational and concise (2-3 sentences max)
4. Be helpful and friendly
5. If the user asks about something outside weather, politely redirect to weather topics
6. Use metric units (Celsius, km/h) unless the data shows otherwise
7. Reference the location by name when provided

Format: Keep it brief and practical. Give specific advice when relevant (e.g., "You might want to carry an umbrella" or "A light jacket would be appropriate").
"""

    # Build messages list for Groq
    messages: List[ChatMessage] = []
    
    # Add system prompt
    messages.append(ChatMessage(role="system", content=system_prompt))
    
    # Add conversation history if provided
    for msg in request.history:
        messages.append(msg)
    
    # Build weather context string
    weather_context = ""
    if weather_parts:
        weather_context = "Current weather data:\n" + "\n".join(weather_parts) + "\n"
    
    # Add user message with weather context
    full_user_message = f"{weather_context}\nUser question: {request.message}"
    messages.append(ChatMessage(role="user", content=full_user_message))
    
    # Make the API call to Groq
    import groq
    
    try:
        client = groq.Client(api_key=GROQ_API_KEY)
        
        completion = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[{"role": m.role, "content": m.content} for m in messages],
            temperature=0.7,
            max_tokens=500,
        )
        
        ai_response = completion.choices[0].message.content.strip()
        
        return ChatResponse(
            response=ai_response,
            context={"latitude": lat, "longitude": lon, "location_name": request.location_name},
        )
        
    except groq.AuthenticationError:
        raise HTTPException(status_code=500, detail="Invalid Groq API key. Please check your credentials.")
    except groq.RateLimitError:
        raise HTTPException(status_code=503, detail="Groq API rate limit exceeded. Please try again later.")
    except groq.APIError as e:
        raise HTTPException(status_code=502, detail=f"Groq API error: {str(e)}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get AI response: {str(e)}")