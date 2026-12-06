"""Road-travel weather intelligence.

The analysis is deliberately layered:

1. geocode endpoints (Open-Meteo),
2. fetch an OSRM road route and sample representative points,
3. fetch Open-Meteo weather at those points,
4. evaluate the estimated travel window (not just the calendar day),
5. compare dates / departure windows and return an evidence-backed result.

It never extrapolates a forecast beyond the dates returned by Open-Meteo, and it
never turns a sampled-route check into a claim of continuous route coverage.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import List, Optional, Sequence, Tuple

from config import (
    ROAD_FORECAST_DAYS,
    ROAD_MAX_COMPARISON_DATES,
    ROAD_MAX_WAYPOINTS,
    ROAD_WEATHER_CONCURRENCY,
)
from intents import DateRange, Slots
from road_rules import road_precautions, vehicle_label, vehicle_note
from routing_service import (
    RoutingError,
    downsample_geometry,
    fetch_route,
    geocode_road_place,
    sample_waypoints,
)
from schemas import (
    ChatRequest,
    DepartureWindow,
    EvidenceItem,
    RiskItem,
    RoadRouteAnalysis,
    RouteDateComparison,
    RoutePlace,
    RouteSegment,
    RouteWaypoint,
)
from weather_rules import (
    COMMON_DISCLAIMER,
    RiskFinding,
    assess_hour,
    dedupe_findings,
    level_rank,
    worst_level,
)
from weather_service import fetch_weather_bundle

OFFICIAL_ALERTS_NOTE = (
    "No verified official weather-alert source is integrated. Open-Meteo forecast "
    "data is not an official warning; check local official alerts before decisions."
)

ROAD_SCOPE_LIMITATION = (
    "Weather-based screening at sampled route points only. This is not a road-safety "
    "guarantee and does not include traffic, closures, landslides, accidents, road "
    "surface conditions, ferry/toll restrictions or official emergency warnings. "
    "OSRM duration is an estimate; the public driving profile does not verify "
    "car/motorcycle/bus-specific restrictions or timing."
)

# Hourly candidate departures screened for a suggested window. Two adjacent hours
# form one candidate departure window.
_CANDIDATE_HOURS = list(range(5, 20))


@dataclass
class RoadTravelResult:
    assessment: str
    evidence: List[EvidenceItem] = field(default_factory=list)
    risks: List[RiskItem] = field(default_factory=list)
    precautions: List[str] = field(default_factory=list)
    missing_info: List[str] = field(default_factory=list)
    followups: List[str] = field(default_factory=list)
    data_scope: str = ""
    official_alerts: str = OFFICIAL_ALERTS_NOTE
    thresholds_note: str = COMMON_DISCLAIMER
    llm_data: str = ""
    fallback: str = ""
    route: Optional[RoadRouteAnalysis] = None


@dataclass
class _Observation:
    index: int
    label: str
    role: str
    latitude: float
    longitude: float
    distance_km: float
    fraction: float
    arrival_local: Optional[str]
    status: str
    hour: Optional[dict] = None
    findings: List[RiskFinding] = field(default_factory=list)
    risk_level: str = "info"
    risk_titles: List[str] = field(default_factory=list)


@dataclass
class _WindowEvaluation:
    date: date
    departure_time: str
    departure_local: str
    arrival_local: Optional[str]
    observations: List[_Observation]
    segments: List[RouteSegment]
    risk_level: str = "info"
    risk_titles: List[str] = field(default_factory=list)
    available_count: int = 0
    total_count: int = 0
    forecast_backed: bool = False
    status: str = "no_data"
    score: Tuple[int, int, int] = (0, 0, 0)


# --- small helpers ---------------------------------------------------------

def _fmt(value: Optional[float], unit: str = "", digits: int = 0) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):.{digits}f}{unit}"
    except (TypeError, ValueError):
        return "—"


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _offset_seconds(bundle: Optional[dict], fallback: int = 0) -> int:
    if not bundle:
        return fallback
    try:
        return int(bundle.get("utc_offset_seconds") or fallback)
    except (TypeError, ValueError):
        return fallback


def _hour_lookup(bundle: Optional[dict]) -> dict:
    result = {}
    for hour in (bundle or {}).get("hourly") or []:
        key = str(hour.get("time") or "")[:13]
        if key:
            result[key] = hour
    return result


def _forecast_dates(bundle: Optional[dict]) -> List[date]:
    dates: List[date] = []
    for day in (bundle or {}).get("daily") or []:
        try:
            dates.append(date.fromisoformat(str(day.get("date"))))
        except (TypeError, ValueError):
            continue
    return dates


def _route_place(candidate: dict) -> RoutePlace:
    return RoutePlace(
        name=candidate.get("name") or "",
        display_name=candidate.get("display_name") or candidate.get("name") or "",
        latitude=float(candidate.get("latitude")),
        longitude=float(candidate.get("longitude")),
        country=candidate.get("country") or "",
        admin1=candidate.get("admin1") or "",
    )


def _place_label(candidate: Optional[dict]) -> str:
    if not candidate:
        return ""
    return candidate.get("display_name") or candidate.get("name") or ""


def _selected_location(request: ChatRequest) -> Optional[dict]:
    if abs(request.latitude) < 1e-9 and abs(request.longitude) < 1e-9:
        return None
    name = (request.location_name or "").strip() or f"{request.latitude:.3f}, {request.longitude:.3f}"
    return {
        "name": name,
        "display_name": name,
        "latitude": request.latitude,
        "longitude": request.longitude,
        "country": "",
        "admin1": "",
    }


def _dedupe_titles(findings: Sequence[RiskFinding], limit: int = 4) -> List[str]:
    titles: List[str] = []
    for finding in dedupe_findings(findings):
        if finding.title not in titles:
            titles.append(finding.title)
        if len(titles) >= limit:
            break
    return titles


def _window_score(findings: Sequence[RiskFinding], available_count: int) -> Tuple[int, int, int]:
    total = sum(level_rank(f.level) for f in findings)
    highs = sum(1 for f in findings if f.level == "high")
    moderates = sum(1 for f in findings if f.level == "moderate")
    # Prefer coverage, then lower risk, then fewer high/moderate findings.
    return (0 if available_count else 1, total, highs + moderates)


def _time_from_hour(hour: int) -> str:
    return f"{hour:02d}:00"


def _requested_dates(slots: Slots) -> Tuple[List[date], bool, str]:
    if slots.travel_dates:
        dates = [item.start for item in slots.travel_dates][:ROAD_MAX_COMPARISON_DATES]
        return dates, False, ""
    if slots.date_range:
        if slots.date_range.days == 1:
            return [slots.date_range.start], False, ""
        return (
            [slots.date_range.start],
            False,
            (
                "The route assessment uses the first day of the requested window "
                f"({slots.date_range.label}) as the departure date."
            ),
        )
    today = date.today()
    return [today, today + timedelta(days=1), today + timedelta(days=2)], True, (
        "No travel date was supplied; this is preliminary planning guidance for "
        "today, tomorrow and the day after, using only forecast data that exists."
    )


def _candidate_departures(explicit: Optional[str]) -> List[str]:
    candidates = {_time_from_hour(hour) for hour in _CANDIDATE_HOURS}
    if explicit:
        candidates.add(explicit)
    return sorted(candidates)


def _two_hour_windows(
    evaluations: Sequence[_WindowEvaluation],
) -> List[Tuple[_WindowEvaluation, _WindowEvaluation]]:
    by_time = {evaluation.departure_time: evaluation for evaluation in evaluations}
    windows = []
    for hour in _CANDIDATE_HOURS[:-1]:
        first = by_time.get(_time_from_hour(hour))
        second = by_time.get(_time_from_hour(hour + 1))
        if first and second:
            windows.append((first, second))
    return windows


def _window_label(first: _WindowEvaluation, second: _WindowEvaluation) -> str:
    return f"{first.departure_time}–{second.departure_time}"


def _window_risk(
    first: _WindowEvaluation, second: _WindowEvaluation
) -> Tuple[str, List[str], Tuple[int, int, int]]:
    level = worst_level([first.risk_level, second.risk_level])
    titles = list(dict.fromkeys(first.risk_titles + second.risk_titles))[:4]
    score = (
        max(first.score[0], second.score[0]),
        first.score[1] + second.score[1],
        first.score[2] + second.score[2],
    )
    return level, titles, score


def _to_departure_window(
    first: _WindowEvaluation, second: _WindowEvaluation, note: str = ""
) -> DepartureWindow:
    level, titles, _ = _window_risk(first, second)
    return DepartureWindow(
        label=_window_label(first, second),
        departure_local=f"{first.date.isoformat()}T{first.departure_time}",
        arrival_local=first.arrival_local,
        risk_level=level,
        risk_titles=titles,
        available=first.available_count > 0 or second.available_count > 0,
        note=note,
    )


# --- evaluation ------------------------------------------------------------

def _evaluate_window(
    route: dict,
    samples: Sequence[dict],
    bundles: Sequence[Optional[dict]],
    origin_offset: int,
    date_value: date,
    departure_time: str,
) -> _WindowEvaluation:
    route_minutes = max(1, int(route.get("duration_minutes") or 1))
    try:
        hour, minute = [int(part) for part in departure_time.split(":")[:2]]
        departure_dt = datetime.combine(date_value, time(hour=hour, minute=minute))
    except (TypeError, ValueError):
        departure_dt = datetime.combine(date_value, time(hour=8, minute=0))

    departure_utc = departure_dt - timedelta(seconds=origin_offset)
    observations: List[_Observation] = []
    for index, sample in enumerate(samples):
        fraction = float(sample.get("fraction") or 0.0)
        minutes_from_origin = int(round(route_minutes * fraction))
        bundle = bundles[index] if index < len(bundles) else None
        offset = _offset_seconds(bundle, origin_offset)
        arrival = departure_utc + timedelta(minutes=minutes_from_origin, seconds=offset)
        arrival_local = arrival.strftime("%Y-%m-%dT%H:%M")

        role = "origin" if index == 0 else ("destination" if index == len(samples) - 1 else "sample")
        if index == 0:
            label = (route.get("origin_name") or "Origin")
        elif index == len(samples) - 1:
            label = (route.get("destination_name") or "Destination")
        else:
            label = f"Route sample {index} ({sample.get('distance_from_origin_km', 0):.0f} km)"

        status = "available"
        hour_data: Optional[dict] = None
        findings: List[RiskFinding] = []
        if bundle is None:
            status = "unavailable"
        else:
            forecast_dates = _forecast_dates(bundle)
            if forecast_dates and arrival.date() > max(forecast_dates):
                status = "outside_horizon"
            elif forecast_dates and arrival.date() < min(forecast_dates):
                status = "no_data"
            else:
                hour_data = _hour_lookup(bundle).get(arrival.strftime("%Y-%m-%dT%H"))
                if hour_data is None:
                    status = "no_data"
                else:
                    findings = assess_hour(hour_data)

        observations.append(
            _Observation(
                index=index,
                label=label,
                role=role,
                latitude=float(sample.get("latitude")),
                longitude=float(sample.get("longitude")),
                distance_km=float(sample.get("distance_from_origin_km") or 0.0),
                fraction=fraction,
                arrival_local=arrival_local,
                status=status,
                hour=hour_data,
                findings=findings,
                risk_level=worst_level([f.level for f in findings]),
                risk_titles=_dedupe_titles(findings),
            )
        )

    segments: List[RouteSegment] = []
    for index in range(len(observations) - 1):
        start = observations[index]
        end = observations[index + 1]
        segment_minutes = max(
            1, int(round(route_minutes * max(0.0, end.fraction - start.fraction)))
        )
        combined = dedupe_findings(start.findings + end.findings)
        if start.status == "available" and end.status == "available":
            weather_status = "available"
        elif start.status == "available" or end.status == "available":
            weather_status = "partial"
        elif "outside_horizon" in {start.status, end.status}:
            weather_status = "outside_horizon"
        else:
            weather_status = "unavailable"

        end_hour = end.hour or {}
        detail_parts = [f"Estimated arrival {end.arrival_local or '—'}"]
        if end.status == "available":
            detail_parts.append(f"rain {_fmt(end_hour.get('precipitation_probability'), '%', 0)}")
            detail_parts.append(f"wind {_fmt(end_hour.get('wind_speed'), ' km/h', 0)}")
            if end_hour.get("wind_gust") is not None:
                detail_parts.append(f"gusts {_fmt(end_hour.get('wind_gust'), ' km/h', 0)}")
        elif end.status == "outside_horizon":
            detail_parts.append("outside the available forecast horizon")
        else:
            detail_parts.append("forecast data unavailable at this point")
        if combined:
            detail_parts.append("flags: " + "; ".join(f.title for f in combined[:3]))

        value = (
            f"{end_hour.get('condition') or 'Forecast unavailable'}"
            if end.status == "available"
            else "No forecast value"
        )
        if end.status == "available" and end_hour.get("temperature") is not None:
            value += f" · {_fmt(end_hour.get('temperature'), '°C', 1)}"

        segments.append(
            RouteSegment(
                index=index,
                start_label=start.label,
                end_label=end.label,
                distance_km=round(max(0.0, end.distance_km - start.distance_km), 1),
                travel_minutes=segment_minutes,
                start_local=start.arrival_local,
                end_local=end.arrival_local,
                weather_status=weather_status,
                condition=end_hour.get("condition") if end.status == "available" else None,
                risk_level=worst_level([f.level for f in combined]),
                risk_titles=_dedupe_titles(combined),
                evidence=[
                    EvidenceItem(
                        label=f"{start.label} → {end.label}",
                        value=value,
                        detail="; ".join(detail_parts),
                    )
                ],
            )
        )

    all_findings = dedupe_findings([f for observation in observations for f in observation.findings])
    available_count = sum(1 for observation in observations if observation.status == "available")
    total_count = len(observations)
    forecast_backed = available_count > 0
    if forecast_backed:
        status = "forecast_backed"
    elif any(observation.status == "outside_horizon" for observation in observations):
        status = "outside_horizon"
    else:
        status = "no_data"

    return _WindowEvaluation(
        date=date_value,
        departure_time=departure_time,
        departure_local=f"{date_value.isoformat()}T{departure_time}",
        arrival_local=observations[-1].arrival_local if observations else None,
        observations=observations,
        segments=segments,
        risk_level=worst_level([f.level for f in all_findings]),
        risk_titles=_dedupe_titles(all_findings),
        available_count=available_count,
        total_count=total_count,
        forecast_backed=forecast_backed,
        status=status,
        score=_window_score(all_findings, available_count),
    )


# --- result builders -------------------------------------------------------

def _missing_result(
    request: ChatRequest,
    origin_name: Optional[str],
    destination_name: Optional[str],
    missing_info: List[str],
    followups: List[str],
    assumption: str = "",
) -> RoadTravelResult:
    status = "missing_places"
    if origin_name:
        status = "missing_destination"
    elif destination_name:
        status = "missing_origin"
    route = RoadRouteAnalysis(
        status=status,
        origin=(
            RoutePlace(name=origin_name, display_name=origin_name)
            if origin_name
            else None
        ),
        destination=(
            RoutePlace(name=destination_name, display_name=destination_name)
            if destination_name
            else None
        ),
        limitations=[
            "No route was fetched because both endpoints were not available.",
            ROAD_SCOPE_LIMITATION,
        ],
    )
    assessment = (
        "I need both a starting point and a destination to assess a road route. "
        "Tell me the origin and destination (for example, 'from Bengaluru to Mysuru'). "
        "I have not guessed either place or invented route weather."
    )
    if assumption:
        assessment += " " + assumption
    return RoadTravelResult(
        assessment=assessment,
        evidence=[],
        risks=[
            RiskItem(
                level="info",
                title="Route details needed",
                detail="Origin and destination are both required for road-weather screening.",
            )
        ],
        precautions=road_precautions("unspecified"),
        missing_info=missing_info,
        followups=followups or ["Where are you starting from, and where are you going?"],
        data_scope="No road route or route weather was analysed.",
        llm_data=(
            "No road route was analysed because the origin or destination is missing. "
            "Do not invent a route, places, travel time or weather values. Ask for the "
            "missing endpoint(s)."
        ),
        fallback=assessment,
        route=route,
    )


def _geocode_failure_result(
    request: ChatRequest,
    status: str,
    title: str,
    detail: str,
    candidates: Optional[List[dict]] = None,
    followups: Optional[List[str]] = None,
) -> RoadTravelResult:
    route = RoadRouteAnalysis(
        status=status,
        limitations=[detail, ROAD_SCOPE_LIMITATION],
    )
    if candidates:
        candidate_models = [_route_place(candidate) for candidate in candidates]
        if status == "ambiguous_destination":
            route.destination_candidates = candidate_models
        else:
            route.origin_candidates = candidate_models
    assessment = f"{title} {detail} I have not guessed a place or fabricated route weather."
    return RoadTravelResult(
        assessment=assessment,
        evidence=[],
        risks=[RiskItem(level="info", title=title, detail=detail)],
        precautions=road_precautions("unspecified"),
        missing_info=["route_endpoint"],
        followups=followups or ["Could you add the country, state or a nearby landmark?"],
        data_scope="No road route or route weather was analysed because geocoding did not resolve an endpoint.",
        llm_data=(
            f"Geocoding failed or was ambiguous: {detail}. Do not choose a place or invent "
            "route/weather values. Ask the user to clarify."
        ),
        fallback=assessment,
        route=route,
    )


# --- main entry point ------------------------------------------------------

async def analyze_road_travel(
    request: ChatRequest, slots: Slots
) -> RoadTravelResult:
    origin_name = (slots.origin or "").strip()
    destination_name = (slots.destination or "").strip()
    assumptions: List[str] = []
    selected = _selected_location(request)

    if not origin_name and not destination_name:
        return _missing_result(
            request,
            origin_name,
            destination_name,
            ["origin", "destination"],
            [
                "Where are you starting from?",
                "Where are you going?",
            ],
        )

    # The selected dashboard location may fill ONE explicitly missing endpoint,
    # but it is always disclosed and never used when both endpoints are missing.
    if not origin_name and destination_name and selected:
        origin_name = selected["name"]
        assumptions.append(
            f"I used the selected dashboard location ({origin_name}) as the origin "
            "because no origin was supplied; tell me if that is wrong."
        )
    if not destination_name and origin_name and selected:
        destination_name = selected["name"]
        assumptions.append(
            f"I used the selected dashboard location ({destination_name}) as the destination "
            "because no destination was supplied; tell me if that is wrong."
        )
    if not origin_name or not destination_name:
        return _missing_result(
            request,
            origin_name or None,
            destination_name or None,
            ["origin" if not origin_name else "destination"],
            [
                "What is the starting point?" if not origin_name else "What is the destination?"
            ],
            assumption=" ".join(assumptions),
        )

    try:
        origin_geo, destination_geo = await asyncio.gather(
            geocode_road_place(origin_name),
            geocode_road_place(destination_name),
        )
    except Exception as exc:  # noqa: BLE001 - graceful upstream failure
        detail = getattr(exc, "detail", None) or "The geocoding service could not be reached."
        return _geocode_failure_result(
            request,
            "geocoding_failed",
            "I could not resolve the route endpoints.",
            str(detail),
        )

    for label, name, result in (
        ("origin", origin_name, origin_geo),
        ("destination", destination_name, destination_geo),
    ):
        if result.get("status") == "not_found":
            return _geocode_failure_result(
                request,
                "geocoding_failed",
                f"I could not find the {label}.",
                f"No geocoding match was returned for '{name}'.",
            )
        if result.get("status") == "ambiguous":
            candidates = result.get("candidates") or []
            names = [
                candidate.get("display_name") or candidate.get("name") or ""
                for candidate in candidates[:4]
            ]
            return _geocode_failure_result(
                request,
                f"ambiguous_{label}",
                f"The {label} name is ambiguous.",
                "Which place did you mean: " + "; ".join(names) + "?",
                candidates=candidates,
                followups=[
                    f"Which {label} did you mean: " + " or ".join(names[:3]) + "?"
                ],
            )

    origin = origin_geo.get("selected") or {}
    destination = destination_geo.get("selected") or {}
    origin_label = _place_label(origin) or origin_name
    destination_label = _place_label(destination) or destination_name

    try:
        route = await fetch_route(
            float(origin.get("latitude")),
            float(origin.get("longitude")),
            float(destination.get("latitude")),
            float(destination.get("longitude")),
        )
    except Exception as exc:  # noqa: BLE001 - graceful upstream failure
        detail = getattr(exc, "detail", None) or "The routing service could not be reached."
        route_model = RoadRouteAnalysis(
            status="routing_failed",
            origin=_route_place(origin),
            destination=_route_place(destination),
            limitations=[str(detail), ROAD_SCOPE_LIMITATION],
        )
        assessment = (
            f"I resolved both places, but no road route could be retrieved ({detail}). "
            "I have not guessed a route, travel time or route weather."
        )
        return RoadTravelResult(
            assessment=assessment,
            evidence=[],
            risks=[RiskItem(level="info", title="Road route unavailable", detail=str(detail))],
            precautions=road_precautions(slots.vehicle),
            missing_info=["route"],
            followups=[
                "Would you like me to retry the route, or should we check the forecast at the destination only?"
            ],
            data_scope="No route geometry or route weather was retrieved.",
            llm_data=(
                f"OSRM routing failed: {detail}. Do not invent route geometry, distance, "
                "travel time or weather values. Explain the failure and offer a retry."
            ),
            fallback=assessment,
            route=route_model,
        )

    route["origin_name"] = origin_label
    route["destination_name"] = destination_label
    samples = sample_waypoints(
        route.get("geometry") or [],
        route.get("distance_km") or 0.0,
        ROAD_MAX_WAYPOINTS,
    )
    if not samples:
        route_model = RoadRouteAnalysis(
            status="routing_failed",
            origin=_route_place(origin),
            destination=_route_place(destination),
            limitations=["The routing service returned no usable geometry.", ROAD_SCOPE_LIMITATION],
        )
        assessment = (
            "The routing service returned no usable road geometry, so I cannot place "
            "representative waypoints or retrieve route weather. I have not invented any."
        )
        return RoadTravelResult(
            assessment=assessment,
            evidence=[],
            risks=[RiskItem(level="info", title="No route geometry", detail=assessment)],
            precautions=road_precautions(slots.vehicle),
            missing_info=["route_geometry"],
            followups=["Would you like me to retry the route?"],
            data_scope="No route geometry or route weather was analysed.",
            llm_data="No route geometry was returned. Do not invent waypoints or weather.",
            fallback=assessment,
            route=route_model,
        )

    bundles = await _fetch_waypoint_weather(samples)
    origin_bundle = bundles[0] if bundles else None
    # If the origin weather call failed, use the nearest available route point's
    # timezone offset for display times. Forecast values are never filled in.
    offset_bundle = origin_bundle or next((bundle for bundle in bundles if bundle), None)
    origin_offset = _offset_seconds(offset_bundle, 0)
    weather_failures = sum(1 for bundle in bundles if bundle is None)
    forecast_dates = sorted(
        {
            day_value
            for bundle in bundles
            if bundle
            for day_value in _forecast_dates(bundle)
        }
    )
    horizon_days = len(forecast_dates)
    requested_dates, preliminary, date_note = _requested_dates(slots)
    outside_requested = bool(
        forecast_dates
        and requested_dates
        and any(
            day_value > max(forecast_dates) or day_value < min(forecast_dates)
            for day_value in requested_dates
        )
    )

    evaluations_by_date: dict[date, List[_WindowEvaluation]] = {}
    candidate_times = _candidate_departures(slots.departure_time)
    for date_value in requested_dates:
        evaluations_by_date[date_value] = [
            _evaluate_window(
                route,
                samples,
                bundles,
                origin_offset,
                date_value,
                departure_time,
            )
            for departure_time in candidate_times
        ]

    explicit_time = slots.departure_time
    primary_eval: Optional[_WindowEvaluation] = None
    best_eval: Optional[_WindowEvaluation] = None
    best_window: Optional[DepartureWindow] = None
    suggested_window: Optional[DepartureWindow] = None

    first_date = requested_dates[0]
    first_evaluations = evaluations_by_date.get(first_date, [])
    if explicit_time:
        primary_eval = next(
            (evaluation for evaluation in first_evaluations if evaluation.departure_time == explicit_time),
            None,
        )
    available_first = [e for e in first_evaluations if e.available_count > 0]
    best_eval = min(available_first, key=lambda e: e.score) if available_first else None
    if primary_eval is None:
        primary_eval = best_eval or (first_evaluations[0] if first_evaluations else None)

    windows = _two_hour_windows(first_evaluations)
    available_windows = [
        (first, second)
        for first, second in windows
        if first.available_count > 0 or second.available_count > 0
    ]
    if available_windows:
        best_pair = min(
            available_windows,
            key=lambda pair: _window_risk(pair[0], pair[1])[2],
        )
        note = (
            "Screened as a two-hour departure window; the displayed waypoint times use the "
            "first hour of the window."
        )
        best_window = _to_departure_window(best_pair[0], best_pair[1], note=note)
        # Suggest a different window only when it is materially better than an
        # explicit departure, or when no departure time was supplied.
        if explicit_time:
            explicit_eval = next(
                (e for e in first_evaluations if e.departure_time == explicit_time),
                None,
            )
            if explicit_eval and best_eval:
                if explicit_eval.score[1] > best_eval.score[1] or explicit_eval.score[2] > best_eval.score[2]:
                    suggested_window = best_window
                else:
                    suggested_window = _to_departure_window(
                        best_pair[0],
                        best_pair[1],
                        note=(
                            "No materially lower-risk screened window was found; this window "
                            "has the same screening level as the requested departure."
                        ),
                    )
        else:
            suggested_window = best_window

    date_comparisons: List[RouteDateComparison] = []
    for date_value in requested_dates:
        evaluations = evaluations_by_date.get(date_value, [])
        available = [evaluation for evaluation in evaluations if evaluation.available_count > 0]
        if explicit_time:
            chosen = next(
                (
                    evaluation
                    for evaluation in available
                    if evaluation.departure_time == explicit_time
                ),
                None,
            )
        else:
            chosen = min(available, key=lambda e: e.score) if available else None
        if chosen is None:
            any_outside = any(evaluation.status == "outside_horizon" for evaluation in evaluations)
            comparisons_status = "outside_horizon" if any_outside else "no_data"
            summary = (
                "No forecast covers this departure date/window; values were not extrapolated."
                if comparisons_status == "outside_horizon"
                else "No usable hourly forecast was returned for this departure window."
            )
            date_comparisons.append(
                RouteDateComparison(
                    date=date_value.isoformat(),
                    label=date_value.strftime("%a %d %b %Y"),
                    status=comparisons_status,
                    forecast_backed=False,
                    risk_level="info",
                    summary=summary,
                )
            )
            continue
        titles = " / ".join(chosen.risk_titles[:3]) or "no high-impact signal"
        summary = (
            f"Lowest screened risk at {chosen.departure_time} ({chosen.risk_level}): {titles}. "
            f"Estimated arrival {chosen.arrival_local or '—'}."
        )
        date_comparisons.append(
            RouteDateComparison(
                date=date_value.isoformat(),
                label=date_value.strftime("%a %d %b %Y"),
                status="forecast_backed",
                forecast_backed=True,
                risk_level=chosen.risk_level,
                departure_local=chosen.departure_local,
                arrival_local=chosen.arrival_local,
                summary=summary,
                evidence=[
                    EvidenceItem(
                        label=date_value.strftime("%a %d %b"),
                        value=f"{chosen.risk_level} screening risk",
                        detail=summary,
                    )
                ],
            )
        )

    if primary_eval is None:
        # No candidate evaluation at all (normally only if there are no samples).
        route_model = RoadRouteAnalysis(
            status="no_weather",
            origin=_route_place(origin),
            destination=_route_place(destination),
            vehicle=slots.vehicle or "unspecified",
            vehicle_label=vehicle_label(slots.vehicle),
            vehicle_note=vehicle_note(slots.vehicle),
            distance_km=round(route.get("distance_km") or 0.0, 1),
            duration_minutes=int(route.get("duration_minutes") or 0),
            route_geometry=downsample_geometry(route.get("geometry") or []),
            sampled_waypoint_count=len(samples),
            coverage_note="No route weather was available.",
            limitations=[ROAD_SCOPE_LIMITATION],
            forecast_horizon_days=horizon_days,
        )
        assessment = (
            f"I found a route from {origin_label} to {destination_label}, but no usable "
            "departure-window weather was returned. I have not invented forecast values."
        )
        return RoadTravelResult(
            assessment=assessment,
            evidence=[],
            risks=[RiskItem(level="info", title="Route weather unavailable", detail=assessment)],
            precautions=road_precautions(slots.vehicle),
            missing_info=["forecast_data"],
            followups=["Would you like me to retry the route weather?"],
            data_scope="Route geometry was retrieved, but no route weather was analysed.",
            llm_data="No route weather is available. Do not invent values.",
            fallback=assessment,
            route=route_model,
        )

    route_model, analysis = _build_success_result(
        request=request,
        slots=slots,
        origin=origin,
        destination=destination,
        origin_label=origin_label,
        destination_label=destination_label,
        route=route,
        samples=samples,
        primary=primary_eval,
        best_eval=best_eval,
        suggested_window=suggested_window,
        departure_windows=_top_departure_windows(first_evaluations),
        date_comparisons=date_comparisons,
        assumptions=assumptions,
        preliminary=preliminary,
        date_note=date_note,
        weather_failures=weather_failures,
        horizon_days=horizon_days,
        requested_dates=requested_dates,
        outside_requested=outside_requested,
    )
    return analysis


async def _fetch_waypoint_weather(
    samples: Sequence[dict],
) -> List[Optional[dict]]:
    semaphore = asyncio.Semaphore(max(1, ROAD_WEATHER_CONCURRENCY))

    async def one(sample: dict, index: int) -> Optional[dict]:
        async with semaphore:
            try:
                return await fetch_weather_bundle(
                    float(sample["latitude"]),
                    float(sample["longitude"]),
                    name=f"Route sample {index}",
                    hours=ROAD_FORECAST_DAYS * 24,
                    days=ROAD_FORECAST_DAYS,
                )
            except Exception:  # noqa: BLE001 - partial coverage is allowed
                return None

    return list(
        await asyncio.gather(*(one(sample, index) for index, sample in enumerate(samples)))
    )


def _top_departure_windows(evaluations: Sequence[_WindowEvaluation]) -> List[DepartureWindow]:
    windows = _two_hour_windows(evaluations)
    available = [
        (first, second)
        for first, second in windows
        if first.available_count > 0 or second.available_count > 0
    ]
    available.sort(key=lambda pair: _window_risk(pair[0], pair[1])[2])
    result: List[DepartureWindow] = []
    seen = set()
    for first, second in available:
        label = _window_label(first, second)
        if label in seen:
            continue
        seen.add(label)
        result.append(
            _to_departure_window(
                first,
                second,
                note=(
                    "Two-hour screening window; displayed waypoint times use the first hour."
                ),
            )
        )
        if len(result) >= 3:
            break
    return result


# --- success result --------------------------------------------------------

def _build_success_result(
    request: ChatRequest,
    slots: Slots,
    origin: dict,
    destination: dict,
    origin_label: str,
    destination_label: str,
    route: dict,
    samples: Sequence[dict],
    primary: _WindowEvaluation,
    best_eval: Optional[_WindowEvaluation],
    suggested_window: Optional[DepartureWindow],
    departure_windows: List[DepartureWindow],
    date_comparisons: List[RouteDateComparison],
    assumptions: List[str],
    preliminary: bool,
    date_note: str,
    weather_failures: int,
    horizon_days: int,
    requested_dates: Sequence[date],
    outside_requested: bool = False,
) -> Tuple[RoadRouteAnalysis, RoadTravelResult]:
    distance_km = round(float(route.get("distance_km") or 0.0), 1)
    duration_minutes = int(route.get("duration_minutes") or 0)
    vehicle = slots.vehicle or "unspecified"
    vehicle_text = vehicle_label(vehicle)
    coverage_note = (
        f"{len(samples)} representative route points were sampled (adaptive to route length, "
        "capped by configuration). These are spot checks, not continuous route coverage."
    )
    if weather_failures:
        coverage_note += (
            f" Weather could not be retrieved for {weather_failures} of {len(samples)} "
            "sampled points; those gaps are disclosed rather than filled in."
        )
    horizon_note = ""
    if horizon_days:
        horizon_note = (
            f"Open-Meteo returned {horizon_days} forecast day(s) for the route. "
            "Dates outside that horizon are marked unavailable; no forecast was extrapolated."
        )
    if outside_requested:
        horizon_note = (
            "At least one requested date is outside the forecast data returned by Open-Meteo. "
            "No values were extrapolated for it."
        )

    waypoints: List[RouteWaypoint] = []
    for observation in primary.observations:
        hour_data = observation.hour or {}
        waypoints.append(
            RouteWaypoint(
                index=observation.index,
                label=observation.label,
                role=observation.role,
                latitude=observation.latitude,
                longitude=observation.longitude,
                distance_from_origin_km=observation.distance_km,
                arrival_local=observation.arrival_local,
                weather_status=observation.status,
                condition=hour_data.get("condition") if observation.status == "available" else None,
                temperature=hour_data.get("temperature") if observation.status == "available" else None,
                precipitation_probability=(
                    hour_data.get("precipitation_probability")
                    if observation.status == "available"
                    else None
                ),
                precipitation_mm=(
                    hour_data.get("precipitation") if observation.status == "available" else None
                ),
                wind_speed=hour_data.get("wind_speed") if observation.status == "available" else None,
                wind_gust=hour_data.get("wind_gust") if observation.status == "available" else None,
                weathercode=hour_data.get("weathercode") if observation.status == "available" else None,
                risk_level=observation.risk_level,
                risk_titles=observation.risk_titles,
            )
        )

    route_model = RoadRouteAnalysis(
        status=(
            "no_weather"
            if primary.available_count <= 0
            else ("partial" if weather_failures or outside_requested else "ok")
        ),
        origin=_route_place(origin),
        destination=_route_place(destination),
        vehicle=vehicle,
        vehicle_label=vehicle_text,
        vehicle_note=vehicle_note(vehicle),
        distance_km=distance_km,
        duration_minutes=duration_minutes,
        duration_is_estimate=True,
        route_geometry=downsample_geometry(route.get("geometry") or []),
        waypoints=waypoints,
        segments=primary.segments,
        departure_local=primary.departure_local,
        departure_assumption=(
            slots.departure_note
            or (
                "No departure time was supplied, so I screened hourly departures and used the "
                "lowest-risk two-hour window for the displayed waypoint times. Ask for a "
                "specific departure time to refine this."
            )
            if not slots.departure_explicit
            else "Departure time supplied by the user."
        ),
        arrival_local=primary.arrival_local,
        suggested_window=suggested_window,
        departure_windows=departure_windows,
        date_comparisons=date_comparisons,
        sampled_waypoint_count=len(samples),
        coverage_note=coverage_note,
        horizon_note=horizon_note,
        limitations=[ROAD_SCOPE_LIMITATION, vehicle_note(vehicle)],
        forecast_horizon_days=horizon_days,
    )

    high_findings: List[RiskItem] = []
    for segment in primary.segments:
        if segment.risk_level not in {"high", "moderate"}:
            continue
        finding_names = segment.risk_titles[:2]
        for name in finding_names:
            high_findings.append(
                RiskItem(
                    level=segment.risk_level,
                    title=f"{segment.start_label} → {segment.end_label}: {name}",
                    detail=(
                        f"Estimated arrival {segment.end_local or '—'}. "
                        f"Route segment screening flagged {name.lower()}."
                    ),
                )
            )
    risks: List[RiskItem] = high_findings[:8]
    if not risks:
        risks.append(
            RiskItem(
                level="info",
                title="No high-impact weather flagged at sampled points",
                detail=(
                    "The screening rules did not flag high or moderate hazards at the sampled "
                    "points. This is not a guarantee that the road or weather is safe."
                ),
            )
        )
    if preliminary:
        risks.append(
            RiskItem(
                level="info",
                title="Preliminary planning guidance",
                detail=(
                    "No travel date was supplied. The comparison covers today, tomorrow and "
                    "the day after only where forecast data exists."
                ),
            )
        )
    if weather_failures:
        risks.append(
            RiskItem(
                level="info",
                title="Partial route-weather coverage",
                detail=coverage_note,
            )
        )
    if horizon_note and outside_requested:
        risks.append(
            RiskItem(
                level="info",
                title="Forecast horizon limit",
                detail=horizon_note,
            )
        )
    risks.append(
        RiskItem(
            level="info",
            title="Vehicle-specific routing not verified",
            detail=vehicle_note(vehicle),
        )
    )

    date_labels = ", ".join(day.strftime("%a %d %b") for day in requested_dates)
    has_forecast_backed_dates = any(item.forecast_backed for item in date_comparisons)
    if preliminary:
        date_scope = (
            "Preliminary planning guidance: no travel date was supplied, so I compared "
            f"{date_labels} where forecasts exist. "
        )
    elif not has_forecast_backed_dates:
        date_scope = (
            f"No forecast-backed screening is available for {date_labels}; the requested "
            "date/window is outside the available forecast data. No values were extrapolated. "
        )
    else:
        date_scope = f"Forecast-backed screening for {date_labels}. "
    if outside_requested and has_forecast_backed_dates:
        date_scope += "Some requested dates are outside the available forecast horizon; no values were extrapolated. "

    if slots.departure_explicit:
        departure_phrase = (
            f"For a departure at {primary.departure_time} on {primary.date.strftime('%a %d %b')}"
        )
    else:
        departure_phrase = (
            f"No departure time was supplied, so I screened hourly departures. The displayed "
            f"route times use the lowest-risk screened window starting at {primary.departure_time} "
            f"on {primary.date.strftime('%a %d %b')}"
        )

    concern_text = ", ".join(primary.risk_titles[:3])
    if primary.risk_level == "high":
        risk_sentence = (
            f"The highest screening level is **high**"
            f"{' for ' + concern_text if concern_text else ''}. Consider shifting to a "
            "lower-risk window or delaying if the trip is flexible."
        )
    elif primary.risk_level == "moderate":
        risk_sentence = (
            f"The highest screening level is **moderate**"
            f"{' for ' + concern_text if concern_text else ''}. Allow extra time, keep a "
            "flexible plan and re-check before leaving."
        )
    elif primary.forecast_backed:
        risk_sentence = (
            "The sampled points did not flag a high or moderate weather hazard, so the "
            "screened risk is **lower**, not zero."
        )
    else:
        risk_sentence = (
            "No usable forecast covers the displayed departure window, so I cannot assign a "
            "weather-risk level. I have not invented one."
        )

    if not slots.departure_explicit and suggested_window:
        suggestion = (
            f"The lowest-risk screened two-hour departure window is **{suggested_window.label}** "
            f"({suggested_window.risk_level} screening risk). "
        )
    elif suggested_window and slots.departure_explicit:
        suggestion = (
            f"The lowest-risk screened two-hour departure window is "
            f"**{suggested_window.label}** ({suggested_window.risk_level} screening risk); "
            f"your requested departure is {primary.departure_time}. "
        )
    else:
        suggestion = ""

    vehicle_sentence = (
        f"Vehicle: {vehicle_text}. "
        + (
            "The public OSRM driving profile does not provide separate car, motorcycle or bus "
            "routing, and vehicle-specific restrictions/timing are not verified. "
            if vehicle != "unspecified"
            else "No vehicle was supplied, so the precautions are generic; tell me if you are "
            "using a car, motorcycle or bus. "
        )
    )

    assessment = (
        f"**Road-weather screening: {origin_label} → {destination_label}.** "
        f"{departure_phrase}. The route is an estimated **{distance_km:g} km / "
        f"~{duration_minutes} min** by the public driving profile. "
        f"{risk_sentence} {suggestion}{date_scope}"
        f"{vehicle_sentence}"
        "This is weather-based decision support, not a road-safety guarantee. Traffic, "
        "closures, landslides, accidents, road-surface conditions and official emergency "
        "warnings are not included; check official local weather and road updates before "
        "departure."
    )
    if assumptions:
        assessment += " " + " ".join(assumptions)
    if date_note:
        assessment += " " + date_note

    evidence: List[EvidenceItem] = [
        EvidenceItem(
            label="Route",
            value=f"{distance_km:g} km · ~{duration_minutes} min estimate",
            detail=(
                f"OSRM / OpenStreetMap; {len(samples)} sampled weather points; "
                "vehicle-specific restrictions and timing not verified."
            ),
        )
    ]
    if suggested_window:
        evidence.append(
            EvidenceItem(
                label="Lowest-risk screened departure",
                value=suggested_window.label,
                detail=(
                    f"{suggested_window.risk_level} screening risk. "
                    "Two-hour window; displayed waypoint times use its first hour."
                ),
            )
        )
    for segment in primary.segments:
        evidence.extend(segment.evidence)
    if date_comparisons:
        for comparison in date_comparisons[:3]:
            evidence.append(
                EvidenceItem(
                    label=comparison.label,
                    value=(
                        f"{comparison.risk_level} risk"
                        if comparison.forecast_backed
                        else "Forecast unavailable"
                    ),
                    detail=comparison.summary,
                )
            )
    evidence = evidence[:13]

    precautions = road_precautions(vehicle)
    precautions.extend(
        [
            "Check official local weather warnings, road closures and traffic updates before departure.",
            "Re-check the forecast shortly before leaving; conditions can change.",
            "Do not drive through flood water; turn back or wait if conditions deteriorate.",
        ]
    )

    missing_info: List[str] = []
    followups: List[str] = []
    if preliminary:
        missing_info.append("travel_date")
        followups.append("Which date are you planning to travel?")
    if not slots.departure_explicit:
        missing_info.append("departure_time")
        followups.append("What time are you planning to leave?")
    if vehicle == "unspecified":
        missing_info.append("vehicle")
        followups.append("Are you travelling by car, motorcycle or bus?")
    if not followups:
        followups.append("Would you like me to compare another date or departure time?")

    data_scope = (
        f"Road route from {origin_label} to {destination_label}, sampled at "
        f"{len(samples)} representative points along the OSRM geometry. "
        f"{coverage_note} Waypoint weather is Open-Meteo forecast data for the estimated "
        "travel window; it is not a continuous route forecast. "
        f"{ROAD_SCOPE_LIMITATION} No official alert source is integrated."
    )
    if horizon_note:
        data_scope += " " + horizon_note

    llm_lines = [
        f"Route: {origin_label} -> {destination_label}",
        f"Vehicle: {vehicle_text} ({vehicle_note(vehicle)})",
        f"Distance: {distance_km:g} km; estimated duration: {duration_minutes} min (OSRM estimate)",
        f"Requested dates: {date_labels}",
        f"Departure: {primary.departure_local}; estimated arrival: {primary.arrival_local or 'unknown'}",
        f"Forecast-backed: {primary.forecast_backed}; preliminary: {preliminary}",
        f"Departure assumption: {route_model.departure_assumption}",
        f"Assessment: {assessment}",
        "Sampled waypoints and segments:",
    ]
    for segment in primary.segments:
        llm_lines.append(
            f"- {segment.start_label} -> {segment.end_label}: "
            f"{segment.risk_level}; {segment.condition or 'no forecast'}; "
            f"arrival {segment.end_local or 'unknown'}"
        )
    if risks:
        llm_lines.append("Risks:")
        llm_lines.extend(f"- {risk.level}: {risk.title} — {risk.detail}" for risk in risks)
    llm_lines.append("Precautions:")
    llm_lines.extend(f"- {precaution}" for precaution in precautions)
    llm_lines.append(f"Missing information: {', '.join(missing_info) or 'none'}")
    llm_lines.append(f"Scope: {data_scope}")
    llm_lines.append(f"Official alerts: {OFFICIAL_ALERTS_NOTE}")
    llm_lines.append(
        "Do not say the route is safe. Say lower risk. Do not claim continuous coverage, "
        "vehicle-specific routing, traffic, closures, landslides, accidents or official warnings."
    )

    fallback = assessment
    if primary.risk_titles:
        fallback += f" Main sampled concern: {primary.risk_titles[0]}."
    fallback += f" {precautions[0]}"

    return route_model, RoadTravelResult(
        assessment=assessment,
        evidence=evidence,
        risks=risks,
        precautions=precautions,
        missing_info=missing_info,
        followups=followups,
        data_scope=data_scope,
        official_alerts=OFFICIAL_ALERTS_NOTE,
        thresholds_note=COMMON_DISCLAIMER,
        llm_data="\n".join(llm_lines),
        fallback=fallback,
        route=route_model,
    )
