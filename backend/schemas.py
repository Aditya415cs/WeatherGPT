"""Pydantic request/response models for the WeatherGPT API.

The chat response is *additive*: the original ``response`` + ``context`` fields
are preserved so older clients keep working, while new optional fields expose
the intent and the structured decision support sections.
"""

from __future__ import annotations

from datetime import date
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
