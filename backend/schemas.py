"""Pydantic request/response models for the WeatherGPT API.

The chat response is *additive*: the original ``response`` + ``context`` fields
are preserved so older clients keep working, while new optional fields expose
the intent and the structured decision support sections.
"""

from __future__ import annotations

from datetime import date, time
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator


# --- Chat models ---

class ChatMessage(BaseModel):
    role: str = Field(default="user", description="'user' or 'assistant'")
    content: str = Field(description="The message content")

    @field_validator("role")
    @classmethod
    def _valid_role(cls, value: str) -> str:
        value = (value or "").strip().lower()
        if value not in {"user", "assistant", "system"}:
            raise ValueError("role must be 'user' or 'assistant'")
        return value

    @field_validator("content")
    @classmethod
    def _content_not_empty(cls, value: str) -> str:
        value = (value or "").strip()
        if not value:
            raise ValueError("history message content cannot be empty")
        return value[:4000]


def _validate_iso_date(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("dates must use YYYY-MM-DD format") from exc
    return value


def _validate_clock_time(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    try:
        parsed = time.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("departure_time must use HH:MM (24-hour) format") from exc
    if parsed.second or parsed.microsecond:
        raise ValueError("departure_time must not include seconds")
    return parsed.strftime("%H:%M")


class ChatRequest(BaseModel):
    message: str = Field(description="User's current question")
    location_name: str = Field(default="", description="Selected city/location name")
    latitude: float = Field(default=0.0, ge=-90.0, le=90.0, description="Latitude")
    longitude: float = Field(default=0.0, ge=-180.0, le=180.0, description="Longitude")
    history: List[ChatMessage] = Field(
        default_factory=list, description="Optional conversation history"
    )

    # Optional structured slots. The backend also extracts these from natural
    # language / history, so clients do not have to send them.
    crop: Optional[str] = Field(default=None, description="Crop name/key")
    sowing_date: Optional[str] = Field(default=None, description="YYYY-MM-DD")
    soil_type: Optional[str] = Field(default=None, description="e.g. sandy, clay, loam")
    irrigation: Optional[str] = Field(default=None, description="Irrigation availability")
    travel_start: Optional[str] = Field(default=None, description="YYYY-MM-DD")
    travel_end: Optional[str] = Field(default=None, description="YYYY-MM-DD")
    destination: Optional[str] = Field(default=None, description="Travel destination")
    origin: Optional[str] = Field(default=None, description="Travel origin")
    travel_mode: Optional[str] = Field(default=None, description="car/flight/train/etc.")
    vehicle: Optional[str] = Field(
        default=None, description="Road vehicle: car, motorcycle or bus"
    )
    departure_time: Optional[str] = Field(
        default=None, description="Local departure time, HH:MM (24-hour)"
    )
    travel_dates: List[str] = Field(
        default_factory=list,
        description="Optional comparison dates in YYYY-MM-DD format",
    )
    activity: Optional[str] = Field(default=None, description="Outdoor activity")
    activity_date: Optional[str] = Field(default=None, description="YYYY-MM-DD")

    @field_validator("message")
    @classmethod
    def _message_not_empty(cls, value: str) -> str:
        value = (value or "").strip()
        if not value:
            raise ValueError("message cannot be empty")
        if len(value) > 2000:
            raise ValueError("message is too long (max 2000 characters)")
        return value

    @field_validator("history")
    @classmethod
    def _trim_history(cls, value: List[ChatMessage]) -> List[ChatMessage]:
        # Keep the prompt bounded; the most recent messages matter most.
        return value[-40:]

    @field_validator(
        "sowing_date", "travel_start", "travel_end", "activity_date"
    )
    @classmethod
    def _dates_iso(cls, value: Optional[str]) -> Optional[str]:
        return _validate_iso_date(value)

    @field_validator("departure_time")
    @classmethod
    def _clock_time(cls, value: Optional[str]) -> Optional[str]:
        return _validate_clock_time(value)

    @field_validator("travel_dates")
    @classmethod
    def _comparison_dates(cls, value: List[str]) -> List[str]:
        cleaned: List[str] = []
        for item in value or []:
            parsed = _validate_iso_date(item)
            if parsed and parsed not in cleaned:
                cleaned.append(parsed)
        if len(cleaned) > 5:
            raise ValueError("travel_dates supports at most 5 dates")
        return cleaned

    @field_validator("vehicle")
    @classmethod
    def _road_vehicle(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        key = value.strip().lower().replace("_", " ")
        aliases = {
            "car": "car",
            "auto": "car",
            "automobile": "car",
            "motorcycle": "motorcycle",
            "motorbike": "motorcycle",
            "motor bike": "motorcycle",
            "two wheeler": "motorcycle",
            "bus": "bus",
            "coach": "bus",
        }
        if not key:
            return None
        if key not in aliases:
            raise ValueError("vehicle must be car, motorcycle or bus")
        return aliases[key]


# --- Structured analysis models ---

class EvidenceItem(BaseModel):
    label: str = Field(description="Short metric/row label")
    value: str = Field(description="The measured/forecast value")
    detail: str = Field(default="", description="Supporting explanation or comparison")


class RiskItem(BaseModel):
    level: str = Field(description="high | moderate | low | info")
    title: str = Field(description="Short risk title")
    detail: str = Field(default="", description="Why the risk was flagged")

    @field_validator("level")
    @classmethod
    def _level(cls, value: str) -> str:
        value = (value or "info").strip().lower()
        if value not in {"high", "moderate", "low", "info"}:
            return "info"
        return value


# --- Road-travel models ---
#
# These are additive. The existing destination-only travel response keeps the
# same shape; a road request simply also populates ``structured.route``.

class RoutePlace(BaseModel):
    name: str = ""
    display_name: str = ""
    # Missing/ungrounded endpoints may carry a name without coordinates. Route
    # coordinates are never fabricated for an unresolved place.
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    country: str = ""
    admin1: str = ""


class RouteWaypoint(BaseModel):
    index: int
    label: str
    role: str = Field(default="sample", description="origin | sample | destination")
    latitude: float
    longitude: float
    distance_from_origin_km: float
    arrival_local: Optional[str] = Field(
        default=None, description="Estimated local arrival, YYYY-MM-DDTHH:MM"
    )
    weather_status: str = Field(
        default="available",
        description="available | unavailable | outside_horizon | after_route_window",
    )
    condition: Optional[str] = None
    temperature: Optional[float] = None
    precipitation_probability: Optional[float] = None
    precipitation_mm: Optional[float] = None
    wind_speed: Optional[float] = None
    wind_gust: Optional[float] = None
    weathercode: Optional[int] = None
    risk_level: str = "info"
    risk_titles: List[str] = Field(default_factory=list)


class RouteSegment(BaseModel):
    index: int
    start_label: str
    end_label: str
    distance_km: float
    travel_minutes: Optional[int] = None
    start_local: Optional[str] = None
    end_local: Optional[str] = None
    weather_status: str = "available"
    condition: Optional[str] = None
    risk_level: str = "info"
    risk_titles: List[str] = Field(default_factory=list)
    evidence: List[EvidenceItem] = Field(default_factory=list)


class DepartureWindow(BaseModel):
    label: str
    departure_local: str
    arrival_local: Optional[str] = None
    risk_level: str = "info"
    risk_titles: List[str] = Field(default_factory=list)
    available: bool = False
    note: str = ""


class RouteDateComparison(BaseModel):
    date: str
    label: str
    status: str = Field(
        default="forecast_backed",
        description="forecast_backed | outside_horizon | no_data",
    )
    forecast_backed: bool = False
    risk_level: str = "info"
    departure_local: Optional[str] = None
    arrival_local: Optional[str] = None
    summary: str = ""
    evidence: List[EvidenceItem] = Field(default_factory=list)


class RoadRouteAnalysis(BaseModel):
    status: str = Field(
        default="ok",
        description=(
            "ok | partial | missing_places | geocoding_failed | ambiguous_place | "
            "routing_failed | no_weather"
        ),
    )
    provider: str = "OSRM / OpenStreetMap"
    origin: Optional[RoutePlace] = None
    destination: Optional[RoutePlace] = None
    origin_candidates: List[RoutePlace] = Field(default_factory=list)
    destination_candidates: List[RoutePlace] = Field(default_factory=list)
    vehicle: str = "unspecified"
    vehicle_label: str = "Vehicle not specified"
    vehicle_note: str = ""
    distance_km: Optional[float] = None
    duration_minutes: Optional[int] = None
    duration_is_estimate: bool = True
    route_geometry: List[List[float]] = Field(
        default_factory=list, description="Downsampled [latitude, longitude] pairs"
    )
    waypoints: List[RouteWaypoint] = Field(default_factory=list)
    segments: List[RouteSegment] = Field(default_factory=list)
    departure_local: Optional[str] = None
    departure_assumption: str = ""
    arrival_local: Optional[str] = None
    suggested_window: Optional[DepartureWindow] = None
    departure_windows: List[DepartureWindow] = Field(default_factory=list)
    date_comparisons: List[RouteDateComparison] = Field(default_factory=list)
    sampled_waypoint_count: int = 0
    coverage_note: str = ""
    horizon_note: str = ""
    limitations: List[str] = Field(default_factory=list)
    forecast_horizon_days: int = 16


class StructuredAnalysis(BaseModel):
    assessment: str = Field(description="Qualified recommendation/assessment")
    evidence: List[EvidenceItem] = Field(default_factory=list)
    risks: List[RiskItem] = Field(default_factory=list)
    precautions: List[str] = Field(default_factory=list)
    missing_info: List[str] = Field(default_factory=list)
    followups: List[str] = Field(default_factory=list)
    data_scope: str = Field(default="", description="What the analysis does/doesn't cover")
    official_alerts: str = Field(
        default="", description="Official-alert availability/limitation"
    )
    thresholds_note: str = Field(
        default="", description="Note that risk thresholds are screening rules"
    )
    route: Optional[RoadRouteAnalysis] = Field(
        default=None, description="Present for road-travel requests only"
    )


class ChatResponse(BaseModel):
    response: str = Field(description="AI-generated (or deterministic fallback) answer")
    context: dict = Field(default_factory=dict, description="Weather context used")
    intent: str = Field(default="general_weather", description="Detected intent")
    intent_label: str = Field(default="General weather", description="Human label")
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    structured: Optional[StructuredAnalysis] = None
    degraded: bool = Field(
        default=False,
        description="True when AI narration or live weather data was unavailable",
    )
    location: dict = Field(default_factory=dict, description="Location used for analysis")
    notes: List[str] = Field(default_factory=list)
