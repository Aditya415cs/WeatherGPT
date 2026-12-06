from __future__ import annotations

from datetime import date, datetime, timedelta

import assistant
import road_travel


TODAY = date.today()
TOMORROW = TODAY + timedelta(days=1)


def _bundle(days: int = 8, offset: int = 19_800) -> dict:
    hourly = []
    daily = []
    for day_index in range(days):
        day = TODAY + timedelta(days=day_index)
        daily.append(
            {
                "date": day.isoformat(),
                "weathercode": 61,
                "condition": "Slight rain",
                "min_temp": 18,
                "max_temp": 26,
                "precipitation_sum": 2,
                "precipitation_probability": 60,
                "max_wind": 20,
                "max_gust": 35,
                "sunrise": "",
                "sunset": "",
                "uv_index_max": 5,
                "et0": 2,
            }
        )
        for hour in range(24):
            hourly.append(
                {
                    "time": f"{day.isoformat()}T{hour:02d}:00",
                    "temperature": 22,
                    "precipitation": 1 if 10 <= hour <= 14 else 0,
                    "precipitation_probability": 60 if 10 <= hour <= 14 else 10,
                    "wind_speed": 20,
                    "wind_gust": 35,
                    "visibility": 10_000,
                    "uv_index": 3,
                    "weathercode": 61,
                    "condition": "Slight rain",
                }
            )
    return {
        "location": "Route point",
        "latitude": 12.9,
        "longitude": 77.5,
        "timezone": "Asia/Kolkata",
        "utc_offset_seconds": offset,
        "fetched_at": datetime.now().isoformat(),
        "current": {},
        "hourly": hourly,
        "daily": daily,
    }


def _patch_road(monkeypatch):
    async def fake_geocode(name: str):
        latitude = 12.9716 if "Bengaluru" in name else 12.2958
        longitude = 77.5946 if "Bengaluru" in name else 76.6394
        return {
            "status": "selected",
            "selected": {
                "name": name,
                "display_name": name,
                "latitude": latitude,
                "longitude": longitude,
                "country": "India",
                "admin1": "Karnataka",
            },
            "candidates": [],
        }

    async def fake_route(*args, **kwargs):
        return {
            "provider": "OSRM / OpenStreetMap",
            "profile": "driving",
            "distance_km": 150.0,
            "duration_minutes": 180,
            "geometry": [[12.9716, 77.5946], [12.6, 77.1], [12.2958, 76.6394]],
        }

    async def fake_weather(*args, **kwargs):
        return _bundle()

    async def fake_llm(system_prompt, messages):
        return "Stub road narrative grounded in the supplied analysis."

    monkeypatch.setattr(road_travel, "geocode_road_place", fake_geocode)
    monkeypatch.setattr(road_travel, "fetch_route", fake_route)
    monkeypatch.setattr(road_travel, "fetch_weather_bundle", fake_weather)
    monkeypatch.setattr(assistant, "call_llm", fake_llm)


def _post(client, message: str, **overrides):
    payload = {
        "message": message,
        "location_name": "Testville",
        "latitude": 10.0,
        "longitude": 20.0,
    }
    payload.update(overrides)
    return client.post("/api/chat", json=payload)


def test_road_chat_returns_additive_route_card(client, monkeypatch):
    _patch_road(monkeypatch)
    response = _post(
        client,
        "Is it safe to drive from Bengaluru to Mysuru tomorrow at 6:30 am?",
        vehicle="car",
    )

    assert response.status_code == 200
    data = response.json()
    route = data["structured"]["route"]

    assert data["intent"] == "travel"
    assert data["intent_label"] == "Road travel"
    assert data["context"]["travel_type"] == "road"
    assert data["context"]["route_status"] == "ok"
    assert data["context"]["weather_available"] is True
    assert data["context"]["sampled_waypoints"] >= 3
    assert route["status"] == "ok"
    assert route["origin"]["name"] == "Bengaluru"
    assert route["destination"]["name"] == "Mysuru"
    assert route["waypoints"]
    assert route["segments"]
    assert route["suggested_window"]
    assert route["departure_local"].startswith(TOMORROW.isoformat())

    # Existing contract remains present.
    assert isinstance(data["response"], str) and data["response"]
    assert data["context"]["model"]
    assert data["location"]["name"]


def test_road_chat_missing_places_is_graceful(client, monkeypatch):
    _patch_road(monkeypatch)
    response = _post(
        client,
        "What is the best time to leave?",
        location_name="",
        latitude=0.0,
        longitude=0.0,
    )

    assert response.status_code == 200
    data = response.json()
    route = data["structured"]["route"]
    assert route["status"] == "missing_places"
    assert data["degraded"] is True
    assert data["structured"]["followups"]


def test_non_road_travel_is_unchanged(client, patch_success):
    response = _post(client, "Is it safe to travel for the next 3 days?")
    data = response.json()

    assert response.status_code == 200
    assert data["intent"] == "travel"
    assert data["intent_label"] == "Travel"
    assert data["structured"]["route"] is None
    assert "lowest weather risk" in data["structured"]["assessment"].lower()
    assert "destination only" in data["structured"]["data_scope"].lower()


def test_invalid_road_request_fields_are_rejected(client):
    bad_vehicle = _post(
        client,
        "Drive from Bengaluru to Mysuru tomorrow",
        vehicle="train",
    )
    assert bad_vehicle.status_code == 422

    bad_time = _post(
        client,
        "Drive from Bengaluru to Mysuru tomorrow",
        departure_time="25:00",
    )
    assert bad_time.status_code == 422

    bad_date = _post(
        client,
        "Drive from Bengaluru to Mysuru",
        travel_dates=["not-a-date"],
    )
    assert bad_date.status_code == 422
