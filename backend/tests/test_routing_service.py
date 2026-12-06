from __future__ import annotations

import asyncio

import routing_service


def test_adaptive_waypoint_count_scales_with_length_and_respects_cap():
    assert routing_service.adaptive_waypoint_count(10) == 3
    assert routing_service.adaptive_waypoint_count(150) == 4
    assert routing_service.adaptive_waypoint_count(1000) == 6
    assert routing_service.adaptive_waypoint_count(1000, max_waypoints=8) == 8


def test_sample_waypoints_includes_endpoints_and_distance_fractions():
    geometry = [[12.9, 77.6], [12.6, 77.2], [12.3, 76.6]]
    points = routing_service.sample_waypoints(geometry, 150.0, max_waypoints=5)

    assert len(points) == 4
    assert points[0]["fraction"] == 0.0
    assert points[-1]["fraction"] == 1.0
    assert points[0]["latitude"] == 12.9
    assert points[0]["longitude"] == 77.6
    assert points[-1]["latitude"] == 12.3
    assert points[-1]["longitude"] == 76.6
    assert points[0]["distance_from_origin_km"] == 0.0
    assert points[-1]["distance_from_origin_km"] == 150.0
    assert all(
        points[index]["fraction"] < points[index + 1]["fraction"]
        for index in range(len(points) - 1)
    )


def test_downsample_geometry_preserves_endpoints():
    geometry = [[float(index), float(index) / 2] for index in range(1000)]
    sampled = routing_service.downsample_geometry(geometry, max_points=25)

    assert len(sampled) == 25
    assert sampled[0] == [0.0, 0.0]
    assert sampled[-1] == [999.0, 499.5]


def test_geocode_prefers_clearly_dominant_city(monkeypatch):
    async def fake_fetch(url, params):
        return {
            "results": [
                {
                    "name": "Bengaluru",
                    "latitude": 12.97,
                    "longitude": 77.59,
                    "country": "India",
                    "country_code": "IN",
                    "admin1": "Karnataka",
                    "population": 8_400_000,
                },
                {
                    "name": "Bengaluru",
                    "latitude": 13.1,
                    "longitude": 77.7,
                    "country": "India",
                    "country_code": "IN",
                    "admin1": "Karnataka",
                    "population": 20_000,
                },
            ]
        }

    monkeypatch.setattr(routing_service, "fetch_open_meteo", fake_fetch)
    result = asyncio.run(routing_service.geocode_road_place("Bengaluru"))

    assert result["status"] == "selected"
    assert result["selected"]["latitude"] == 12.97


def test_geocode_keeps_genuinely_ambiguous_places(monkeypatch):
    async def fake_fetch(url, params):
        return {
            "results": [
                {
                    "name": "Springfield",
                    "latitude": 39.8,
                    "longitude": -89.6,
                    "country": "United States",
                    "country_code": "US",
                    "admin1": "Illinois",
                    "population": 114_000,
                },
                {
                    "name": "Springfield",
                    "latitude": 42.1,
                    "longitude": -72.6,
                    "country": "United States",
                    "country_code": "US",
                    "admin1": "Massachusetts",
                    "population": 155_000,
                },
            ]
        }

    monkeypatch.setattr(routing_service, "fetch_open_meteo", fake_fetch)
    result = asyncio.run(routing_service.geocode_road_place("Springfield"))

    assert result["status"] == "ambiguous"
    assert result["selected"] is None
    assert len(result["candidates"]) == 2


def test_geocode_uses_query_disambiguator(monkeypatch):
    async def fake_fetch(url, params):
        return {
            "results": [
                {
                    "name": "Springfield",
                    "latitude": 39.8,
                    "longitude": -89.6,
                    "country": "United States",
                    "country_code": "US",
                    "admin1": "Illinois",
                    "population": 114_000,
                },
                {
                    "name": "Springfield",
                    "latitude": 42.1,
                    "longitude": -72.6,
                    "country": "United States",
                    "country_code": "US",
                    "admin1": "Massachusetts",
                    "population": 155_000,
                },
            ]
        }

    monkeypatch.setattr(routing_service, "fetch_open_meteo", fake_fetch)
    result = asyncio.run(
        routing_service.geocode_road_place("Springfield, Massachusetts")
    )

    assert result["status"] == "selected"
    assert result["selected"]["admin1"] == "Massachusetts"


def test_fetch_route_normalizes_osrm_geometry(monkeypatch):
    async def fake_json(url, params):
        return {
            "code": "Ok",
            "routes": [
                {
                    "distance": 150_000,
                    "duration": 10_800,
                    "geometry": {
                        "coordinates": [[77.59, 12.97], [77.2, 12.6], [76.6, 12.3]]
                    },
                }
            ],
        }

    monkeypatch.setattr(routing_service, "_get_json", fake_json)
    route = asyncio.run(
        routing_service.fetch_route(12.97, 77.59, 12.3, 76.6)
    )

    assert route["distance_km"] == 150.0
    assert route["duration_minutes"] == 180
    assert route["geometry"] == [[12.97, 77.59], [12.6, 77.2], [12.3, 76.6]]
