"""Replaceable road-routing and geocoding service.

The MVP uses the public OSRM demo server and Open-Meteo geocoding. Both live
behind small functions so a self-hosted or commercial provider can replace them
without changing the analysis layer.

The public OSRM profile used here is the standard ``driving`` profile. It does
NOT distinguish cars, motorcycles and buses. Vehicle labels in the analysis are
therefore about precautions only, never about verified vehicle-specific routing.
"""

from __future__ import annotations

import math
from typing import List, Optional, Sequence

import httpx

from config import (
    GEOCODING_URL,
    OSRM_BASE_URL,
    OSRM_PROFILE,
    OSRM_TIMEOUT_SECONDS,
    ROAD_MAX_WAYPOINTS,
)
from weather_service import fetch_open_meteo


class RoutingError(Exception):
    """A routing/geocoding failure that should degrade gracefully."""

    def __init__(self, detail: str, status: str = "routing_failed"):
        super().__init__(detail)
        self.detail = detail
        self.status = status


def _clean(value: object) -> str:
    return str(value or "").strip()


def _display_name(result: dict) -> str:
    name = _clean(result.get("name"))
    admin1 = _clean(result.get("admin1"))
    country = _clean(result.get("country"))
    country_code = _clean(result.get("country_code")).upper()
    parts: List[str] = []
    for part in (name, admin1, country):
        if part and part not in parts:
            parts.append(part)
    if not parts:
        return country_code or "Unknown place"
    if country_code and country_code not in {p.upper() for p in parts}:
        parts[-1] = f"{parts[-1]} ({country_code})"
    return ", ".join(parts)


def normalize_candidate(result: dict) -> dict:
    """Convert one Open-Meteo geocoding result into a stable plain dict."""
    return {
        "name": _clean(result.get("name")) or _clean(result.get("country")),
        "display_name": _display_name(result),
        "latitude": float(result.get("latitude")),
        "longitude": float(result.get("longitude")),
        "country": _clean(result.get("country")),
        "country_code": _clean(result.get("country_code")).upper(),
        "admin1": _clean(result.get("admin1")),
        "population": result.get("population"),
    }


def _has_disambiguator(query: str, candidate: dict) -> bool:
    """True when the query itself names the candidate's country/admin area."""
    lower = " ".join(query.lower().replace(",", " ").split())
    tokens = [token for token in lower.split() if len(token) >= 3]
    for field in ("country", "admin1"):
        value = _clean(candidate.get(field)).lower()
        if value and len(value) >= 3:
            if value in lower:
                return True
            # Accept common short forms such as "US" / "USA".
            if value in {"united states", "united states of america"} and "usa" in tokens:
                return True
    return False


def _pick_disambiguated(query: str, candidates: Sequence[dict]) -> Optional[dict]:
    matches = [candidate for candidate in candidates if _has_disambiguator(query, candidate)]
    return matches[0] if len(matches) == 1 else None


def _population(result: Optional[dict]) -> float:
    try:
        return float((result or {}).get("population") or 0)
    except (TypeError, ValueError):
        return 0.0


async def geocode_road_place(name: str, limit: int = 5) -> dict:
    """Resolve a road endpoint, preserving ambiguity instead of guessing.

    Returns ``{"status": "selected"|"not_found"|"ambiguous", "selected": ...,
    "candidates": [...]}``. Network/HTTP failures are raised so the caller can
    return a graceful data-unavailable response.
    """
    query = _clean(name)
    if len(query) < 2:
        return {"status": "not_found", "selected": None, "candidates": [], "query": query}

    data = await fetch_open_meteo(
        GEOCODING_URL,
        {
            "name": query,
            "count": max(1, min(limit, 8)),
            "language": "en",
            "format": "json",
        },
    )
    results = [normalize_candidate(item) for item in (data.get("results") or [])]
    if not results:
        return {"status": "not_found", "selected": None, "candidates": [], "query": query}

    selected = _pick_disambiguated(query, results)
    if selected is None and len(results) > 1:
        first, second = results[0], results[1]
        # Well-known cities can produce several same-name villages. Prefer the
        # clearly dominant result, but keep genuinely close calls ambiguous.
        if (
            first.get("name", "").casefold() == second.get("name", "").casefold()
            and _population(first) >= 100_000
            and _population(first) >= 3 * max(1.0, _population(second))
        ):
            selected = first

    if selected is not None:
        return {
            "status": "selected",
            "selected": selected,
            "candidates": results,
            "query": query,
        }

    if len(results) == 1:
        return {
            "status": "selected",
            "selected": results[0],
            "candidates": results,
            "query": query,
        }

    return {
        "status": "ambiguous",
        "selected": None,
        "candidates": results[:5],
        "query": query,
    }


async def _get_json(url: str, params: dict) -> dict:
    """Small seam so routing can be tested without real network calls."""
    async with httpx.AsyncClient(timeout=OSRM_TIMEOUT_SECONDS) as client:
        try:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as exc:
            raise RoutingError(
                f"Routing service returned HTTP {exc.response.status_code}.",
                "routing_failed",
            ) from exc
        except httpx.RequestError as exc:
            raise RoutingError(
                "Routing service timed out or could not be reached.",
                "routing_failed",
            ) from exc
        except ValueError as exc:
            raise RoutingError(
                "Routing service returned invalid JSON.", "routing_failed"
            ) from exc
    if not isinstance(data, dict):
        raise RoutingError("Routing service returned invalid data.", "routing_failed")
    return data


async def fetch_route(
    origin_lat: float,
    origin_lon: float,
    destination_lat: float,
    destination_lon: float,
    profile: Optional[str] = None,
) -> dict:
    """Fetch one OSRM road route and normalise geometry to ``[lat, lon]``."""
    profile = (profile or OSRM_PROFILE or "driving").strip() or "driving"
    coordinates = (
        f"{origin_lon:.6f},{origin_lat:.6f};"
        f"{destination_lon:.6f},{destination_lat:.6f}"
    )
    url = f"{OSRM_BASE_URL}/route/v1/{profile}/{coordinates}"
    data = await _get_json(
        url,
        {
            "overview": "full",
            "geometries": "geojson",
            "steps": "false",
            "alternatives": "false",
        },
    )
    if _clean(data.get("code")) != "Ok":
        message = _clean(data.get("message")) or _clean(data.get("code")) or "no route"
        raise RoutingError(
            f"No drivable route was returned by the routing service ({message}).",
            "routing_failed",
        )

    routes = data.get("routes") or []
    if not routes:
        raise RoutingError("The routing service returned no route.", "routing_failed")
    route = routes[0] or {}
    try:
        distance_m = float(route.get("distance"))
        duration_s = float(route.get("duration"))
    except (TypeError, ValueError) as exc:
        raise RoutingError(
            "The routing service returned an invalid distance or duration.",
            "routing_failed",
        ) from exc

    raw_geometry = ((route.get("geometry") or {}).get("coordinates") or [])
    geometry: List[List[float]] = []
    for pair in raw_geometry:
        try:
            lon = float(pair[0])
            lat = float(pair[1])
        except (TypeError, ValueError, IndexError):
            continue
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            point = [round(lat, 6), round(lon, 6)]
            if not geometry or geometry[-1] != point:
                geometry.append(point)

    if len(geometry) < 2:
        raise RoutingError(
            "The routing service returned no usable road geometry.",
            "routing_failed",
        )

    return {
        "provider": "OSRM / OpenStreetMap",
        "profile": profile,
        "distance_km": max(0.0, distance_m / 1000.0),
        "duration_minutes": max(1, int(round(duration_s / 60.0))),
        "geometry": geometry,
    }


# --- Geometry helpers -------------------------------------------------------

_EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    return 2.0 * _EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def adaptive_waypoint_count(distance_km: float, max_waypoints: Optional[int] = None) -> int:
    """Choose a small number of representative checks based on route length."""
    cap = max(3, min(int(max_waypoints or ROAD_MAX_WAYPOINTS), 8))
    distance = max(0.0, float(distance_km or 0.0))
    if distance <= 30:
        wanted = 3
    else:
        wanted = int(math.ceil(distance / 60.0)) + 1
    return max(3, min(cap, wanted))


def _cumulative_distances(geometry: Sequence[Sequence[float]]) -> List[float]:
    cumulative = [0.0]
    for index in range(1, len(geometry)):
        prev = geometry[index - 1]
        cur = geometry[index]
        cumulative.append(
            cumulative[-1] + haversine_km(prev[0], prev[1], cur[0], cur[1])
        )
    return cumulative


def _point_at_distance(
    geometry: Sequence[Sequence[float]], cumulative: Sequence[float], target: float
) -> List[float]:
    if target <= 0:
        return [float(geometry[0][0]), float(geometry[0][1])]
    total = cumulative[-1]
    if target >= total:
        return [float(geometry[-1][0]), float(geometry[-1][1])]
    for index in range(1, len(cumulative)):
        if cumulative[index] >= target:
            segment = cumulative[index] - cumulative[index - 1]
            if segment <= 0:
                return [float(geometry[index][0]), float(geometry[index][1])]
            ratio = (target - cumulative[index - 1]) / segment
            lat = geometry[index - 1][0] + ratio * (
                geometry[index][0] - geometry[index - 1][0]
            )
            lon = geometry[index - 1][1] + ratio * (
                geometry[index][1] - geometry[index - 1][1]
            )
            return [round(float(lat), 6), round(float(lon), 6)]
    return [float(geometry[-1][0]), float(geometry[-1][1])]


def sample_waypoints(
    geometry: Sequence[Sequence[float]],
    distance_km: float,
    max_waypoints: Optional[int] = None,
) -> List[dict]:
    """Sample endpoints plus intermediate points at cumulative-distance fractions.

    These are representative weather checks, not a claim of continuous coverage.
    """
    if not geometry:
        return []
    if len(geometry) == 1:
        return [
            {
                "latitude": float(geometry[0][0]),
                "longitude": float(geometry[0][1]),
                "distance_from_origin_km": 0.0,
                "fraction": 0.0,
            }
        ]

    cumulative = _cumulative_distances(geometry)
    total = cumulative[-1]
    count = adaptive_waypoint_count(
        distance_km if distance_km is not None else total, max_waypoints
    )
    points: List[dict] = []
    for index in range(count):
        fraction = index / (count - 1)
        target = total * fraction
        point = _point_at_distance(geometry, cumulative, target)
        points.append(
            {
                "latitude": point[0],
                "longitude": point[1],
                "distance_from_origin_km": round(
                    (distance_km or total) * fraction, 2
                ),
                "fraction": round(fraction, 4),
            }
        )
    return points


def downsample_geometry(
    geometry: Sequence[Sequence[float]], max_points: int = 250
) -> List[List[float]]:
    """Keep map payloads bounded while preserving both endpoints."""
    if len(geometry) <= max_points:
        return [[float(point[0]), float(point[1])] for point in geometry]
    max_points = max(2, max_points)
    step = (len(geometry) - 1) / (max_points - 1)
    selected = []
    for index in range(max_points):
        point = geometry[min(len(geometry) - 1, int(round(index * step)))]
        selected.append([float(point[0]), float(point[1])])
    return selected
