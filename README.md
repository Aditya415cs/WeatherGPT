# WeatherGPT

A responsive weather dashboard web application with an AI weather chatbot.

## Tech Stack

- **Frontend**: React + Vite + TypeScript
- **Backend**: Python + FastAPI
- **Weather Data**: Open-Meteo API
- **AI Chatbot**: Groq API

## Project Structure

```
WeatherGPT/
├── frontend/          # React + Vite + TypeScript
│   ├── src/
│   ├── index.html
│   ├── package.json
│   └── ...
├── backend/           # FastAPI
│   ├── main.py
│   ├── .env.example
│   └── ...
├── .gitignore
└── README.md
```

## Setup & Run

### Prerequisites

- Node.js (v18+)
- Python (v3.10+)

### 1. Backend

```bash
cd backend
python -m venv venv
# Activate venv:
# Windows: .\venv\Scripts\activate
# macOS/Linux: source venv/bin/activate

pip install -r requirements.txt  # or: pip install fastapi uvicorn

# Create .env file:
cp .env.example .env
# Edit .env and add your GROQ_API_KEY

# Run the backend:
uvicorn main:app --reload
# Server will run at http://127.0.0.1:8000
```

### 2. Frontend

```bash
cd frontend
npm install

# Start the development server:
npm run dev
# Server will run at http://localhost:5173
```

### 3. Combined (development)

You can run both concurrently:

```bash
# In one terminal:
cd backend && uvicorn main:app --reload

# In another terminal:
cd frontend && npm run dev
```

The frontend will proxy API calls to the backend, or you can configure Vite's `server.proxy` to route `/api` requests to the backend.

## Environment Variables

See `.env.example` in the `backend/` directory for the expected variables. Never commit real API keys.

## MVP Features (planned)

1. Weather dashboard - current weather, hourly forecast, 7-day forecast
2. AI weather chat - answers using real weather data
3. Responsive UI for desktop and mobile browsers