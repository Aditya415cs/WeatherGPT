# WeatherGPT

A responsive, dark-themed weather dashboard with live forecasts and an AI weather
assistant.

- **Frontend**: React + Vite + TypeScript (no UI framework — hand-written CSS)
- **Backend**: Python + FastAPI
- **Weather data**: [Open-Meteo](https://open-meteo.com) (no key required)
- **AI assistant**: [Groq](https://groq.com) chat completions

## Features

- Search any city and pick from real geocoding results
- Current conditions: temperature, condition, feels-like, humidity, wind,
  visibility, UV index, precipitation, sunrise and sunset
- 12-hour hourly forecast with precipitation chance
- 7-day forecast with daily low/high temperature ranges
- Weather decision assistant for five intents: general weather, agriculture,
  travel, outdoor activities and weather risks
- Road-travel intelligence for cars, motorcycles and buses: origin/destination
  extraction, OSRM/OpenStreetMap routing, adaptive sampled waypoints, travel-window
  weather, segment risk, suggested departure windows and date comparisons
- Inline SVG route map showing the real sampled road geometry, origin/destination
  and sampled weather points (no new map dependency)
- Every answer is grounded in the selected location's live current/hourly/daily
  forecast. The assistant returns a short narrative plus a structured card with
  the assessment, forecast evidence, risks, precautions, follow-up questions and
  data-scope limits
- Category suggestions for crops, trips, outdoor plans and risk checks
- Honest degradation: if Groq or live weather is unavailable, the API still
  returns HTTP 200 with a deterministic, data-only answer and `degraded: true`
- Chat history and the selected location survive switching between the
  Dashboard and Chat tabs
- Responsive layout for desktop and mobile

## Project structure

```
WeatherGPT/
├── backend/
│   ├── main.py             # FastAPI app: weather + chat endpoints
│   ├── schemas.py          # request/response + structured-analysis models
│   ├── intents.py          # intent classification, dates, slot extraction
│   ├── assistant.py        # per-intent analysis, Groq narration, fallback
│   ├── routing_service.py  # geocoding, OSRM route, adaptive waypoint sampling
│   ├── road_travel.py      # travel windows, segment/date analysis, horizon checks
│   ├── road_rules.py       # vehicle-aware non-numeric road precautions
│   ├── crops.py            # crop-requirement profiles
│   ├── weather_rules.py    # hazard thresholds + activity precautions
│   ├── weather_service.py  # Open-Meteo fetch, cache, bundle, mapping
│   ├── config.py           # env/secrets and API configuration
│   ├── tests/              # mocked pytest suite
│   ├── requirements.txt
│   ├── .env.example        # copy to .env and add your Groq key
│   └── ...
├── frontend/
│   ├── src/
│   │   ├── App.tsx         # header, navigation, shared location/chat state
│   │   ├── api.ts          # typed API client
│   │   ├── types.ts        # backend response + session types
│   │   ├── components/     # dashboard, chat, icons
│   │   ├── App.css         # design system / component styles
│   │   └── index.css       # theme, reset, background
│   ├── index.html
│   ├── .env.example
│   └── package.json
├── test_backend.py         # live API smoke script
├── test_chat.py            # live chat smoke script
├── .gitignore
└── README.md
```

## Setup & run

### Prerequisites

- Node.js 18+
- Python 3.10+

### 1. Backend

```bash
cd backend
python -m venv venv
# Windows:        .\venv\Scripts\activate
# macOS/Linux:    source venv/bin/activate

pip install -r requirements.txt

# Create your env file and add a Groq key (https://console.groq.com/keys):
cp .env.example .env

# Run the API (loads backend/.env automatically):
uvicorn main:app --reload
# -> http://127.0.0.1:8000
```

If `GROQ_API_KEY` is missing or invalid, weather still works and `/api/chat`
returns a deterministic data-only assessment with `degraded: true` instead of an
error. The default model is `openai/gpt-oss-120b`; override it with `GROQ_MODEL`.

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
# -> http://localhost:5173
```

The frontend calls the backend directly using `VITE_WEATHER_API_URL`
(default `http://127.0.0.1:8000`); CORS for the Vite ports is enabled in the
backend. No proxy is required.

## Decision support

The assistant classifies each question deterministically into one of five
intents, then builds a structured analysis from the live forecast before asking
Groq to narrate it. The structured analysis is the source of truth; the LLM does
not invent measurements.

| Intent | What it does |
| --- | --- |
| `general_weather` | Current conditions and a short daily outlook |
| `agriculture` | Screens a supported crop (rice, wheat, maize, tomato, potato) against rainfall, temperature and dry-spell thresholds |
| `travel` | Road-route weather for cars, motorcycles and buses when an origin/destination route is requested; otherwise the original destination-only forecast comparison |
| `activity` | Screens an outdoor activity against rain, wind, heat, cold and other hazards |
| `weather_risk` | Lists which configured hazard thresholds were triggered and why |

### Road travel

Road questions such as “Is it safe to drive from Bengaluru to Mysuru tomorrow?”,
“What is the best time to leave?” and “Compare tomorrow with the day after” use a
separate road-travel path:

1. Geocode the origin and destination through Open-Meteo, returning explicit
   candidates instead of guessing when a name is ambiguous.
2. Fetch a real OSRM road route and sample a small number of representative
   waypoints. Sampling is adaptive to route length and capped by
   `ROAD_MAX_WAYPOINTS`; these are spot checks, not continuous route coverage.
3. Fetch Open-Meteo weather at those sampled points and evaluate the estimated
   travel window, including rain, precipitation probability, wind/gusts and
   thunderstorm indicators.
4. Compare route segments and requested dates, screen two-hour departure windows,
   and return the route map, segment forecast, precautions and limitations.

Vehicle choice changes the practical precautions only. The public OSRM demo uses
a standard driving profile and does **not** distinguish car, motorcycle and bus.
Vehicle-specific restrictions, clearances and timing accuracy are not verified.

Important limits:

- A selected dashboard location may fill one explicitly missing route endpoint,
  but the assumption is always disclosed and a follow-up asks you to confirm it.
- The assistant never silently assumes an 08:00 departure. If no time is given it
  screens hourly departure windows and labels any time used for displayed
  waypoint arrivals.
- Forecasts are used only for dates returned by Open-Meteo. Dates outside the
  available horizon are marked unavailable; nothing is extrapolated.
- Road answers are weather-based screening, not a road-safety guarantee. Traffic,
  closures, landslides, accidents, road-surface conditions and official emergency
  warnings are not included unless separately integrated.
- Agriculture is a weather-based screening aid. Soil, variety, irrigation and
  management also matter; the assistant never claims weather alone determines
  suitability and never invents soil properties.
- Risk thresholds are configurable screening rules, not official safety
  standards. No official alert source is integrated, so answers explicitly tell
  you to check local official warnings.
- Forecasts are not guarantees, and the assistant never guarantees safety.

## API endpoints

| Method | Path | Description |
| --- | --- | --- |
| GET | `/health` | Health check |
| GET | `/api/weather/search?q=` | Geocoding / city search |
| GET | `/api/weather/current?lat=&lon=&name=` | Current conditions |
| GET | `/api/weather/hourly?lat=&lon=&hours=` | Hourly forecast |
| GET | `/api/weather/daily?lat=&lon=` | 7-day forecast |
| POST | `/api/chat` | Weather decision assistant (deterministic analysis + Groq narration) |

`POST /api/chat` keeps the original request fields and adds optional slots:

```json
{
  "message": "Can I grow rice next week?",
  "location_name": "Ludhiana, Punjab, India",
  "latitude": 30.901,
  "longitude": 75.8573,
  "history": [{ "role": "user", "content": "..." }],
  "crop": "rice",
  "sowing_date": "2026-06-15",
  "soil_type": "loam",
  "irrigation": "drip",
  "vehicle": "car",
  "departure_time": "06:30",
  "travel_dates": ["2026-12-07", "2026-12-08"]
}
```

`vehicle` accepts `car`, `motorcycle` or `bus`; `departure_time` is 24-hour
`HH:MM`; `travel_dates` accepts up to five ISO dates for comparison. These are
optional because the assistant also extracts them from the message and history.

The response keeps `response` and `context` for compatibility, and adds
`intent`, `intent_label`, `confidence`, `structured`, `degraded`, `location` and
`notes`. Road requests additionally populate `structured.route` with endpoints,
route geometry, sampled waypoints, segments, departure windows, date comparisons
and explicit coverage/horizon limits. When the LLM is unavailable, `response` is
the deterministic assessment and `degraded` is `true`.

## Checks

```bash
# Backend automated tests (mocked weather + LLM)
cd backend
python -m pytest tests -q

# Frontend type-check + production build
cd ../frontend
npm run build
```

Optional live smoke scripts (free port 8000 first):

```bash
python test_backend.py
python test_chat.py
```

## Notes

- Never commit real API keys. `backend/.env` is git-ignored; only
  `.env.example` is tracked.
- The backend also loads `backend/.env` when started from another directory.
- If the UI ever shows stale data, make sure only **one** backend is running on
  port 8000 (`netstat -ano | findstr :8000`) and restart it after backend changes.
