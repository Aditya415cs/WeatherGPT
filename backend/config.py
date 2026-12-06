"""Central configuration for the WeatherGPT backend.

All secrets stay on the backend. Nothing here is exposed to the frontend.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# Load backend/.env explicitly (independent of the current working directory).
_ENV_PATH = Path(__file__).resolve().parent / ".env"
load_dotenv(_ENV_PATH)

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
# `openai/gpt-oss-120b` is available on the current Groq model list.
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

OPEN_METEO_BASE_URL = os.getenv(
    "OPEN_METEO_BASE_URL", "https://api.open-meteo.com/v1"
).rstrip("/")
GEOCODING_URL = os.getenv(
    "GEOCODING_URL", "https://geocoding-api.open-meteo.com/v1/search"
)

# Road routing. The public OSRM demo only exposes the standard driving profile;
# car/motorcycle/bus are not separate routing profiles. Keep this configurable
# so a self-hosted or commercial provider can replace it later.
OSRM_BASE_URL = os.getenv(
    "OSRM_BASE_URL", "https://router.project-osrm.org"
).rstrip("/")
OSRM_PROFILE = os.getenv("OSRM_PROFILE", "driving")
try:
    OSRM_TIMEOUT_SECONDS = float(os.getenv("OSRM_TIMEOUT_SECONDS", "20"))
except ValueError:
    OSRM_TIMEOUT_SECONDS = 20.0

# Road-weather sampling limits. Waypoints are representative checks, not
# continuous coverage. The hard cap keeps upstream Open-Meteo usage bounded.
try:
    ROAD_MAX_WAYPOINTS = max(3, min(8, int(os.getenv("ROAD_MAX_WAYPOINTS", "6"))))
except ValueError:
    ROAD_MAX_WAYPOINTS = 6
try:
    ROAD_MAX_COMPARISON_DATES = max(
        1, min(5, int(os.getenv("ROAD_MAX_COMPARISON_DATES", "3")))
    )
except ValueError:
    ROAD_MAX_COMPARISON_DATES = 3
try:
    ROAD_WEATHER_CONCURRENCY = max(
        1, min(6, int(os.getenv("ROAD_WEATHER_CONCURRENCY", "4")))
    )
except ValueError:
    ROAD_WEATHER_CONCURRENCY = 4

# Open-Meteo supports a 16-day forecast. Never extrapolate beyond returned data.
ROAD_FORECAST_DAYS = 16

# Short cache for Open-Meteo responses to avoid repeated calls during a chat.
# Set WEATHER_CACHE_TTL=0 to disable.
try:
    WEATHER_CACHE_TTL = int(os.getenv("WEATHER_CACHE_TTL", "300"))
except ValueError:
    WEATHER_CACHE_TTL = 300
