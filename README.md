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
- AI chat grounded in the selected location's live weather
  (suggested questions, Enter to send, Shift+Enter for a newline, retry on error)
- Responsive layout for desktop and mobile

## Project structure

```
WeatherGPT/
├── backend/
│   ├── main.py            # FastAPI app: weather + chat endpoints
│   ├── requirements.txt
│   ├── .env.example       # copy to .env and add your Groq key
│   └── ...
├── frontend/
│   ├── src/
│   │   ├── App.tsx        # header, navigation, shared location state
│   │   ├── api.ts         # typed API client
│   │   ├── types.ts       # backend response types
│   │   ├── components/    # dashboard, chat, icons
│   │   ├── App.css        # design system / component styles
│   │   └── index.css      # theme, reset, background
│   ├── index.html
│   ├── .env.example
│   └── package.json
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

If `GROQ_API_KEY` is missing, weather still works but `/api/chat` returns a clear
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

## API endpoints

| Method | Path | Description |
| --- | --- | --- |
| GET | `/health` | Health check |
| GET | `/api/weather/search?q=` | Geocoding / city search |
| GET | `/api/weather/current?lat=&lon=&name=` | Current conditions |
| GET | `/api/weather/hourly?lat=&lon=&hours=` | Hourly forecast |
| GET | `/api/weather/daily?lat=&lon=` | 7-day forecast |
| POST | `/api/chat` | AI assistant (Groq) |

## Checks

```bash
# Frontend type-check + production build
cd frontend
npx tsc --noEmit
npm run build
```

## Notes

- Never commit real API keys. `backend/.env` is git-ignored; only
  `.env.example` is tracked.
- If the UI ever shows stale data, make sure only **one** backend is running on
  port 8000 (`netstat -ano | findstr :8000`) and restart it after backend changes.
