from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta

import road_travel
from intents import DateRange, Slots
from routing_service import RoutingError
from schemas import ChatRequest


TODAY = date.today()
TOMORROW = TODAY + timedelta(days=1)
DAY_AFTER = TODAY + timedelta(days=2)


def make_bundle(
    days: int = 8,
    offset: int = 19_800,
    code: int = 61,
    precipitation: float = 1.0,
    probability: float = 60.0,
    wind: float = 20.0,
    gust: float = 35.0,
    temperature: float = 22.0,
    include_hourly: bool = True,
) -> dict:
    hourly = []
    daily = []
    for day_index in range(days):
        day = TODAY + timedelta(days=day_index)
        daily.append(
            {
                "date": day.isoformat(),
                "weathercode": code,
                "condition": "Slight rain",
                "min_temp": 18,
                "max_temp": 26,
                "precipitation_sum": 2,
                "precipitation_probability": probability,
                "max_wind": wind,
                "max_gust": gust,
                "sunrise": "",
                "sunset": "",
                "uv_index_max": 5,
                "et0": 2,
            }
        )
        if not include_hourly:
            continue
        for hour in range(24):
            hourly.append(
                {
                    "time": f"{day.isoformat()}T{hour:02d}:00",
                    "temperature": temperature,
                    "precipitation": precipitation if 10 <= hour <= 14 else 0,
                    "precipitation_probability": probability if 10 <= hour <= 14 else 10,
                    "wind_speed": wind,
                    "wind_gust": gust,
                    "visibility": 10_000,
                    "uv_index": 3,
                    "weathercode": code,
                    "condition": "Slight rain" if code != 95 else "Thunderstorm",
                }
            )
    return {
        "location": "Test route point",
        "latitude": 12.9,
        "longitude": 77.5,
        "timezone": "Asia/Kolkata",
        "utc_offset_seconds": offset,
        "fetched_at": datetime.now().isoformat(),
        "current": {},
        "hourly": hourly,
        "daily": daily,
    }


def route_payload() -> dict:
    return {
        "provider": "OSRM / OpenStreetMap",
        "profile": "driving",
        "distance_km": 300.0,
        "duration_minutes": 360,
        "geometry": [
            [12.9716, 77.5946],
            [12.75, 77.25],
            [12.55, 76.9],
            [12.4, 76.75],
            [12.2958, 76.6394],
        ],
    }


def make_slots(
    origin: str | None = "Bengaluru",
    destination: str | None = "Mysuru",
    date_offset: int = 1,
    departure: str | None = None,
    vehicle: str | None = "car",
    comparison_offsets: list[int] | None = None,
) -> Slots:
    date_range = None
    if date_offset is not None:
        target = TODAY + timedelta(days=date_offset)
        date_range = DateRange(target, target, target.strftime("%a %d %b %Y"), True)
    slots = Slots(
        origin=origin,
        destination=destination,
        road_requested=True,
        vehicle=vehicle,
        date_range=date_range,
        departure_time=departure,
        departure_explicit=bool(departure),
    )
    if comparison_offsets:
        slots.travel_dates = [
            DateRange(
                TODAY + timedelta(days=offset),
                TODAY + timedelta(days=offset),
                (TODAY + timedelta(days=offset)).strftime("%a %d %b %Y"),
                True,
            )
            for offset in comparison_offsets
        ]
        slots.compare_dates = True
        slots.date_range = slots.travel_dates[0]
    return slots


def request(message: str = "Is it safe to drive from Bengaluru to Mysuru tomorrow?", **kwargs) -> ChatRequest:
    payload = {
        "message": message,
        "location_name": kwargs.pop("location_name", ""),
        "latitude": kwargs.pop("latitude", 0.0),
        "longitude": kwargs.pop("longitude", 0.0),
    }
    return ChatRequest(**payload, **kwargs)


def patch_road(
    monkeypatch,
    bundle: dict | None = None,
    weather_factory=None,
    geocode_factory=None,
    route_exception: Exception | None = None,
):
    bundle = bundle or make_bundle()

    async def fake_geocode(name: str):
        if geocode_factory:
            return await geocode_factory(name)
        latitude = 12.9716 if "Bengaluru" in name or "Origin" in name else 12.2958
        longitude = 77.5946 if "Bengaluru" in name or "Origin" in name else 76.6394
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
        if route_exception:
            raise route_exception
        return route_payload()

    async def fake_weather(latitude, longitude, **kwargs):
        if weather_factory:
            return await weather_factory(latitude, longitude, **kwargs)
        return bundle

    monkeypatch.setattr(road_travel, "geocode_road_place", fake_geocode)
    monkeypatch.setattr(road_travel, "fetch_route", fake_route)
    monkeypatch.setattr(road_travel, "fetch_weather_bundle", fake_weather)


def run_analysis(slots: Slots, req: ChatRequest | None = None):
    return asyncio.run(road_travel.analyze_road_travel(req or request(), slots))


def test_road_route_samples_waypoints_and_evaluates_travel_window(monkeypatch):
    patch_road(monkeypatch)
    result = run_analysis(make_slots(departure="06:30"))

    route = result.route
    assert route.status == "ok"
    assert route.origin and route.destination
    assert route.distance_km == 300.0
    assert route.duration_minutes == 360
    assert route.duration_is_estimate is True
    assert len(route.route_geometry) >= 2
    assert len(route.waypoints) == 6
    assert len(route.segments) == 5
    assert route.sampled_waypoint_count == 6
    assert route.departure_local == f"{TOMORROW.isoformat()}T06:30"
    assert route.waypoints[0].weather_status == "available"
    assert route.waypoints[0].arrival_local.startswith(TOMORROW.isoformat())
    assert "representative route points" in route.coverage_note
    assert "continuous route coverage" in result.data_scope
    assert "not a road-safety guarantee" in result.assessment.lower()
    assert "does not provide separate car, motorcycle or bus routing" in result.assessment
    assert "No verified official weather-alert source" in result.official_alerts


def test_missing_departure_screens_windows_and_discloses_assumption(monkeypatch):
    patch_road(monkeypatch)
    result = run_analysis(make_slots(departure=None))

    route = result.route
    assert route.status == "ok"
    assert route.departure_local is not None
    assert "No departure time was supplied" in route.departure_assumption
    assert route.suggested_window is not None
    assert "–" in route.suggested_window.label
    assert route.departure_windows
    assert "departure_time" in result.missing_info
    assert any("what time" in question.lower() for question in result.followups)
    assert "screened hourly departures" in result.assessment


def test_vehicle_specific_precautions_without_routing_claims(monkeypatch):
    patch_road(monkeypatch)
    result = run_analysis(make_slots(vehicle="motorcycle"))

    assert result.route.vehicle == "motorcycle"
    assert "motorcycle" in result.route.vehicle_note.lower()
    assert any("helmet" in precaution.lower() for precaution in result.precautions)
    assert "vehicle-specific restrictions" in result.route.vehicle_note.lower()


def test_missing_vehicle_is_asked_not_assumed(monkeypatch):
    patch_road(monkeypatch)
    result = run_analysis(make_slots(vehicle=None))

    assert result.route.vehicle == "unspecified"
    assert "vehicle" in result.missing_info
    assert any("car, motorcycle or bus" in question for question in result.followups)
    assert "No vehicle was supplied" in result.assessment


def test_date_comparison_returns_forecast_backed_rows(monkeypatch):
    patch_road(monkeypatch)
    result = run_analysis(
        make_slots(departure="07:00", comparison_offsets=[1, 2])
    )

    comparisons = result.route.date_comparisons
    assert len(comparisons) == 2
    assert all(item.forecast_backed for item in comparisons)
    assert all(item.status == "forecast_backed" for item in comparisons)
    assert comparisons[0].departure_local.startswith(TOMORROW.isoformat())
    assert comparisons[1].departure_local.startswith(DAY_AFTER.isoformat())


def test_date_outside_horizon_is_not_extrapolated(monkeypatch):
    patch_road(monkeypatch)
    result = run_analysis(make_slots(date_offset=30, departure="07:00"))

    route = result.route
    assert route.status == "no_weather"
    assert route.date_comparisons
    assert route.date_comparisons[0].status == "outside_horizon"
    assert route.date_comparisons[0].forecast_backed is False
    assert all(
        waypoint.weather_status == "outside_horizon" for waypoint in route.waypoints
    )
    assert all(waypoint.temperature is None for waypoint in route.waypoints)
    assert "extrapolated" in result.assessment.lower()
    assert "forecast-backed screening for" not in result.assessment.lower()
    assert "no forecast-backed screening is available" in result.assessment.lower()


def test_partial_waypoint_weather_failure_is_disclosed(monkeypatch):
    async def weather_factory(latitude, longitude, **kwargs):
        # Origin and destination only; intermediate samples fail.
        if any(abs(latitude - value) < 1e-6 for value in (12.9716, 12.2958)):
            return make_bundle()
        return None

    patch_road(monkeypatch, weather_factory=weather_factory)
    result = run_analysis(make_slots(departure="07:00"))

    route = result.route
    assert route.status == "partial"
    assert "Weather could not be retrieved" in route.coverage_note
    assert any(
        risk.title == "Partial route-weather coverage" for risk in result.risks
    )
    assert route.waypoints[0].weather_status == "available"
    assert route.waypoints[-1].weather_status == "available"
    assert any(
        waypoint.weather_status == "unavailable" for waypoint in route.waypoints[1:-1]
    )


def test_missing_destination_asks_for_it(monkeypatch):
    patch_road(monkeypatch)
    result = run_analysis(make_slots(destination=None))

    assert result.route.status == "missing_destination"
    assert result.route.origin is not None
    assert result.route.origin.latitude is None
    assert result.route.origin.longitude is None
    assert "destination" in result.missing_info
    assert result.followups
    assert "both a starting point and a destination" in result.assessment.lower()


def test_selected_location_can_fill_one_missing_endpoint_with_disclosure(monkeypatch):
    patch_road(monkeypatch)
    req = request(location_name="Bengaluru", latitude=12.9716, longitude=77.5946)
    result = run_analysis(make_slots(origin=None), req)

    assert result.route.status == "ok"
    assert result.route.origin is not None
    assert "selected dashboard location" in result.assessment
    assert "tell me if that is wrong" in result.assessment


def test_ambiguous_geocoding_returns_candidates(monkeypatch):
    async def geocode_factory(name: str):
        if "Bengaluru" in name:
            return {
                "status": "ambiguous",
                "selected": None,
                "candidates": [
                    {
                        "name": "Bengaluru",
                        "display_name": "Bengaluru, Karnataka, India",
                        "latitude": 12.97,
                        "longitude": 77.59,
                        "country": "India",
                        "admin1": "Karnataka",
                    },
                    {
                        "name": "Bengaluru",
                        "display_name": "Bengaluru, Ontario, Canada",
                        "latitude": 44.0,
                        "longitude": -79.0,
                        "country": "Canada",
                        "admin1": "Ontario",
                    },
                ],
            }
        return {
            "status": "selected",
            "selected": {
                "name": name,
                "display_name": name,
                "latitude": 12.3,
                "longitude": 76.6,
                "country": "India",
                "admin1": "Karnataka",
            },
            "candidates": [],
        }

    patch_road(monkeypatch, geocode_factory=geocode_factory)
    result = run_analysis(make_slots())

    assert result.route.status == "ambiguous_origin"
    assert len(result.route.origin_candidates) == 2
    assert "Which origin did you mean" in result.followups[0]


def test_routing_failure_does_not_invent_a_route(monkeypatch):
    patch_road(monkeypatch, route_exception=RoutingError("No drivable route", "routing_failed"))
    result = run_analysis(make_slots())

    assert result.route.status == "routing_failed"
    assert result.route.waypoints == []
    assert result.route.distance_km is None
    assert "have not guessed a route" in result.assessment.lower()


def test_missing_hourly_forecast_does_not_fabricate_values(monkeypatch):
    patch_road(monkeypatch, bundle=make_bundle(include_hourly=False))
    result = run_analysis(make_slots(departure="07:00"))

    assert result.route.status == "no_weather"
    assert all(waypoint.temperature is None for waypoint in result.route.waypoints)
    assert "not invented" in result.assessment.lower() or "no usable" in result.assessment.lower()


def test_high_risk_hourly_weather_is_flagged_and_not_called_safe(monkeypatch):
    patch_road(
        monkeypatch,
        bundle=make_bundle(code=95, precipitation=12.0, gust=80.0, probability=95.0),
    )
    result = run_analysis(make_slots(departure="07:00"))

    assert result.route.status == "ok"
    assert result.route.segments
    assert any(risk.level == "high" for risk in result.risks)
    assert "high" in result.assessment.lower()
    assert "safe" not in result.assessment.lower().replace("safety", "")
    assert "not a road-safety guarantee" in result.assessment.lower()
