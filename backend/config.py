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

# Short cache for Open-Meteo responses to avoid repeated calls during a chat.
# Set WEATHER_CACHE_TTL=0 to disable.
try:
    WEATHER_CACHE_TTL = int(os.getenv("WEATHER_CACHE_TTL", "300"))
except ValueError:
    WEATHER_CACHE_TTL = 300
