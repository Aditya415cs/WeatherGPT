"""Weather decision assistant orchestration.

The analysis is deterministic and grounded in the retrieved forecast *before*
the LLM is called. The LLM only narrates that analysis in 2-4 sentences; if the
LLM (or live weather data) is unavailable, a transparent deterministic fallback
is returned instead of a fabricated answer.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import List, Optional, Sequence, Tuple

from config import GROQ_API_KEY, GROQ_MODEL
from crops import CropRequirement, crop_options, get_crop, find_crops
from intents import (
    DateRange,
    IntentResult,
    Slots,
    classify_intent,
    extract_slots,
    parse_iso_range,
)
from schemas import (
    ChatRequest,
    ChatResponse,
    EvidenceItem,
    RiskItem,
    RoadRouteAnalysis,
    StructuredAnalysis,
)
from weather_rules import (
    COMMON_DISCLAIMER,
    RiskFinding,
    activity_precautions,
    assess_day,
    assess_hour,
    dedupe_findings,
    level_rank,
    worst_level,
)
from weather_service import fetch_weather_bundle
from road_travel import analyze_road_travel

OFFICIAL_ALERTS_NOTE = (
    "No verified official weather-alert source is integrated. Open-Meteo forecast "
    "data is not an official warning; check local official alerts before decisions."
)

MAX_FORECAST_DAYS = 7


@dataclass
class Analysis:
    intent: str
    assessment: str
    evidence: List[EvidenceItem] = field(default_factory=list)
    risks: List[RiskItem] = field(default_factory=list)
    precautions: List[str] = field(default_factory=list)
    missing_info: List[str] = field(default_factory=list)
    followups: List[str] = field(default_factory=list)
    data_scope: str = ""
    official_alerts: str = OFFICIAL_ALERTS_NOTE
    thresholds_note: str = ""
    llm_data: str = ""
    fallback: str = ""
    notes: List[str] = field(default_factory=list)
    route: Optional[RoadRouteAnalysis] = None


# ---------------------------------------------------------------------------
# Small formatting helpers
# ---------------------------------------------------------------------------

def _fmt(value, unit: str = "", digits: int = 1) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):.{digits}f}{unit}"
    except (TypeError, ValueError):
        return "—"


def _location_label(request: ChatRequest, bundle: Optional[dict]) -> str:
    if request.location_name:
        return request.location_name
    if bundle and bundle.get("location"):
        return str(bundle["location"])
    if request.latitude or request.longitude:
        return f"{request.latitude:.3f}, {request.longitude:.3f}"
    return "the selected location"


def _current_line(bundle: dict, location: str) -> str:
    current = bundle.get("current") or {}
    parts = []
    if current.get("temperature") is not None:
        parts.append(
            f"{_fmt(current.get('temperature'), '°C')} and "
            f"{current.get('condition') or 'unknown conditions'}"
        )
    if current.get("feels_like") is not None:
        parts.append(f"feels like {_fmt(current.get('feels_like'), '°C')}")
    if current.get("humidity") is not None:
        parts.append(f"humidity {_fmt(current.get('humidity'), '%', 0)}")
    if current.get("wind_speed") is not None:
        gust = (
            f" (gusts {_fmt(current.get('wind_gust'), ' km/h', 0)})"
            if current.get("wind_gust") is not None
            else ""
        )
        parts.append(f"wind {_fmt(current.get('wind_speed'), ' km/h', 0)}{gust}")
    if current.get("uv_index") is not None:
        parts.append(f"UV {_fmt(current.get('uv_index'), '', 1)}")
    if current.get("visibility") is not None:
        parts.append(f"visibility {_fmt(current.get('visibility', 0) / 1000.0, ' km', 1)}")
    if not parts:
        return f"No current conditions are available for {location}."
    return f"Current in {location}: " + "; ".join(parts) + "."


def _day_line(day: dict) -> str:
    weekday = day.get("weekday") or ""
    date_str = day.get("date") or ""
    label = " ".join(part for part in [weekday, date_str] if part)
    rain_prob = _fmt(day.get("precipitation_probability"), "%", 0)
    rain_mm = _fmt(day.get("precipitation_sum"), " mm", 1)
    gust = _fmt(day.get("max_gust"), " km/h", 0)
    return (
        f"{label}: {day.get('condition') or 'unknown'}, "
        f"{_fmt(day.get('min_temp'), '°C')}–{_fmt(day.get('max_temp'), '°C')}, "
        f"rain {rain_prob} ({rain_mm}), gusts {gust}."
    )


def _day_evidence(day: dict) -> EvidenceItem:
    weekday = day.get("weekday") or ""
    date_str = day.get("date") or ""
    label = " ".join(part for part in [weekday, date_str] if part) or "Day"
    detail = (
        f"Rain {_fmt(day.get('precipitation_probability'), '%', 0)} "
        f"({_fmt(day.get('precipitation_sum'), ' mm', 1)}); "
        f"gusts {_fmt(day.get('max_gust'), ' km/h', 0)}"
    )
    if day.get("weathercode") in (95, 96, 99):
        detail += "; thunderstorm forecast"
    return EvidenceItem(
        label=label,
        value=(
            f"{_fmt(day.get('min_temp'), '°C')}–{_fmt(day.get('max_temp'), '°C')} · "
            f"{day.get('condition') or 'unknown'}"
        ),
        detail=detail,
    )


def _current_evidence(bundle: dict) -> EvidenceItem:
    current = bundle.get("current") or {}
    detail_parts = []
    if current.get("feels_like") is not None:
        detail_parts.append(f"feels like {_fmt(current.get('feels_like'), '°C')}")
    if current.get("humidity") is not None:
        detail_parts.append(f"humidity {_fmt(current.get('humidity'), '%', 0)}")
    if current.get("wind_speed") is not None:
        detail_parts.append(f"wind {_fmt(current.get('wind_speed'), ' km/h', 0)}")
    return EvidenceItem(
        label="Current",
        value=(
            f"{_fmt(current.get('temperature'), '°C')} · "
            f"{current.get('condition') or 'unknown'}"
        ),
        detail="; ".join(detail_parts),
    )


def _default_range(days: int) -> DateRange:
    today = date.today()
    end = today + timedelta(days=max(0, days - 1))
    label = (
        today.strftime("%a %d %b %Y")
        if days == 1
        else f"{today.strftime('%a %d %b')} – {end.strftime('%a %d %b %Y')}"
    )
    return DateRange(today, end, label, explicit=False)


def _select_days(
    bundle: dict, date_range: Optional[DateRange], default_days: int
) -> Tuple[List[dict], str]:
    daily = bundle.get("daily") or []
    if not daily:
        return [], "No daily forecast data is available."
    if date_range is None:
        return daily[:default_days], ""

    selected = []
    for day in daily:
        try:
            day_date = date.fromisoformat(str(day.get("date")))
        except (TypeError, ValueError):
            continue
        if date_range.start <= day_date <= date_range.end:
            selected.append(day)

    if selected:
        note = ""
        if len(selected) < date_range.days:
            note = (
                f"Only {len(selected)} of {date_range.days} requested day(s) fall "
                f"within the available {len(daily)}-day forecast."
            )
        if date_range.out_of_range:
            note = (note + " " if note else "") + (
                "The requested window extends beyond the available forecast horizon."
            )
        return selected, note.strip()

    fallback_days = daily[:default_days]
    return fallback_days, (
        f"The requested window ({date_range.label}) is outside the available "
        f"forecast; using the next {len(fallback_days)} day(s) as a preliminary view."
    )


def _hours_for_date(bundle: dict, date_str: str) -> List[dict]:
    return [
        hour
        for hour in (bundle.get("hourly") or [])
        if str(hour.get("time") or "").startswith(str(date_str))
    ]


def _combined_findings(bundle: dict, day: dict) -> List[RiskFinding]:
    findings = list(assess_day(day))
    for hour in _hours_for_date(bundle, day.get("date") or ""):
        findings.extend(assess_hour(hour))
    return dedupe_findings(findings)


def _risk_items_for_days(
    per_day: Sequence[Tuple[dict, List[RiskFinding]]], max_per_day: int = 3, max_total: int = 9
) -> List[RiskItem]:
    items: List[RiskItem] = []
    for day, findings in per_day:
        chosen = [f for f in findings if f.level in {"high", "moderate"}]
        for finding in chosen[:max_per_day]:
            label = " ".join(
                part for part in [day.get("weekday"), day.get("date")] if part
            )
            items.append(
                RiskItem(
                    level=finding.level,
                    title=f"{label}: {finding.title}".strip(": "),
                    detail=finding.detail,
                )
            )
        if len(items) >= max_total:
            break
    return items[:max_total]


def _titles(findings: Sequence[RiskFinding], limit: int = 3) -> str:
    titles = []
    for finding in findings:
        if finding.level in {"high", "moderate"} and finding.title not in titles:
            titles.append(finding.title)
        if len(titles) >= limit:
            break
    return ", ".join(titles)


def _asks_official_alerts(text: str) -> bool:
    return bool(re.search(r"\b(alerts?|warnings?|official)\b", text or "", re.I))


# ---------------------------------------------------------------------------
# Analysis builders
# ---------------------------------------------------------------------------

def _general_analysis(
    request: ChatRequest, bundle: dict, slots: Slots, location: str
) -> Analysis:
    daily = bundle.get("daily") or []
    today_days = daily[:2]
    per_day = [(day, _combined_findings(bundle, day)) for day in today_days]
    all_findings = dedupe_findings([f for _, findings in per_day for f in findings])
    risks = [
        RiskItem(level=f.level, title=f.title, detail=f.detail)
        for f in all_findings
        if f.level in {"high", "moderate"}
    ]

    current = bundle.get("current") or {}
    current_text = _current_line(bundle, location)
    if today_days:
        assessment = current_text + " " + _day_line(today_days[0])
    else:
        assessment = current_text

    evidence = [_current_evidence(bundle)]
    evidence.extend(_day_evidence(day) for day in daily[:3])

    precautions = []
    if current.get("precipitation_probability") is not None and current.get("precipitation_probability") >= 40:
        precautions.append("Carry rain protection; rain is possible in the current hour.")
    if current.get("uv_index") is not None and current.get("uv_index") >= 6:
        precautions.append("Use sun protection if you will be outside for long.")
    if current.get("wind_speed") is not None and current.get("wind_speed") >= 25:
        precautions.append("Secure loose items and expect breezier conditions.")
    if not precautions:
        precautions.append("Check the forecast again before heading out.")
        precautions.append("Conditions can change; the daily outlook is a guide, not a guarantee.")

    llm_lines = [
        f"Location: {location}",
        current_text,
        "Next days:",
    ]
    llm_lines.extend(_day_line(day) for day in daily[:4])
    if risks:
        llm_lines.append("Notable hazards:")
        llm_lines.extend(f"- {r.level}: {r.title} — {r.detail}" for r in risks[:3])

    assessment = (
        "**General weather assessment.** " + assessment
        + " This is a forecast, not a guarantee."
    )

    return Analysis(
        intent="general_weather",
        assessment=assessment,
        evidence=evidence,
        risks=risks,
        precautions=precautions,
        missing_info=[],
        followups=[
            "Would you like a day-by-day outlook?",
            "Ask me about travel, crops, or an outdoor activity for decision support.",
        ],
        data_scope=(
            f"Forecast for {location}. It covers weather at this location only; "
            "official alerts are not integrated."
        ),
        official_alerts=OFFICIAL_ALERTS_NOTE,
        thresholds_note=COMMON_DISCLAIMER if risks else "",
        llm_data="\n".join(llm_lines),
        fallback=(
            assessment
            + (f" Main hazard: {risks[0].title}." if risks else "")
            + f" {precautions[0]}"
        ),
    )


def _crop_unknown_analysis(
    request: ChatRequest, bundle: dict, slots: Slots, location: str, unknown: str
) -> Analysis:
    daily = (bundle.get("daily") or [])[:7]
    rain_total = sum((day.get("precipitation_sum") or 0.0) for day in daily)
    mins = [day.get("min_temp") for day in daily if day.get("min_temp") is not None]
    maxs = [day.get("max_temp") for day in daily if day.get("max_temp") is not None]
    temp_range = (
        f"{_fmt(min(mins), '°C')}–{_fmt(max(maxs), '°C')}" if mins and maxs else "unavailable"
    )

    evidence = [_current_evidence(bundle)]
    evidence.append(
        EvidenceItem(
            label="Next 7 days",
            value=f"{temp_range} · {_fmt(rain_total, ' mm', 1)} rain",
            detail="Weather summary only; no crop-specific profile is available for this crop.",
        )
    )

    assessment = (
        f"I don't have a documented weather-suitability profile for **{unknown}** yet, "
        f"so I can't give a crop-specific assessment. I can still summarise the weather "
        f"for {location}: the next 7 days show about {_fmt(rain_total, ' mm', 1)} of rain "
        f"and a temperature range of {temp_range}."
    )
    return Analysis(
        intent="agriculture",
        assessment=assessment,
        evidence=evidence,
        risks=[],
        precautions=[
            "Tell me the crop name so I can check whether a documented screening profile exists.",
            "A soil test and local extension advice are more reliable than weather data alone for crop choice.",
        ],
        missing_info=["crop_profile", "sowing_date", "soil_type", "irrigation"],
        followups=[
            f"Which crop are you considering? This MVP has screening profiles for: {', '.join(crop_options())}.",
            "When do you plan to sow?",
            "What is your soil type (sandy, clay, loam)?",
            "Do you have irrigation available?",
        ],
        data_scope=(
            f"Weather summary for {location}. No crop-specific agronomic profile is available "
            "for the named crop; no suitability rating is being guessed."
        ),
        official_alerts=OFFICIAL_ALERTS_NOTE,
        thresholds_note="No crop thresholds were applied because no documented profile exists.",
        llm_data=(
            f"Location: {location}\nUser asked about an unsupported crop: {unknown}.\n"
            f"Weather: {temp_range}; rain next 7 days ~{_fmt(rain_total, ' mm', 1)}.\n"
            "Do NOT invent crop requirements. Say the profile is unavailable and ask which "
            "supported crop they mean."
        ),
        fallback=assessment + " " + "Which crop are you considering?",
    )


def _crop_missing_analysis(request: ChatRequest, bundle: dict, location: str) -> Analysis:
    daily = (bundle.get("daily") or [])[:7]
    rain_total = sum((day.get("precipitation_sum") or 0.0) for day in daily)
    mins = [day.get("min_temp") for day in daily if day.get("min_temp") is not None]
    maxs = [day.get("max_temp") for day in daily if day.get("max_temp") is not None]
    temp_range = (
        f"{_fmt(min(mins), '°C')}–{_fmt(max(maxs), '°C')}" if mins and maxs else "unavailable"
    )

    assessment = (
        "To assess crop suitability I need to know which crop you're considering. "
        f"For context, {location} has about {_fmt(rain_total, ' mm', 1)} of forecast rain "
        f"over the next 7 days and a temperature range of {temp_range}. "
        "Weather alone cannot determine suitability; soil, water supply and variety matter too."
    )
    return Analysis(
        intent="agriculture",
        assessment=assessment,
        evidence=[
            _current_evidence(bundle),
            EvidenceItem(
                label="Next 7 days",
                value=f"{temp_range} · {_fmt(rain_total, ' mm', 1)} rain",
                detail="Context only; a crop profile is required for a suitability assessment.",
            ),
        ],
        risks=[],
        precautions=[
            "Share the crop and intended sowing window so I can compare the forecast with documented ranges.",
            "Plan a soil test and confirm irrigation availability before choosing a crop.",
        ],
        missing_info=["crop", "sowing_date", "soil_type", "irrigation"],
        followups=[
            f"Which crop are you considering? This MVP has screening profiles for: {', '.join(crop_options())}.",
            "When do you plan to sow?",
            "What is your soil type (sandy, clay, loam)?",
            "Do you have irrigation available?",
        ],
        data_scope=(
            f"Weather context for {location}. No crop-specific assessment is possible without "
            "a crop name; no requirements are being invented."
        ),
        official_alerts=OFFICIAL_ALERTS_NOTE,
        thresholds_note="No crop thresholds were applied because the crop is missing.",
        llm_data=(
            f"Location: {location}\nThe user did not name a crop.\n"
            f"Weather context: {temp_range}; rain next 7 days ~{_fmt(rain_total, ' mm', 1)}.\n"
            "Ask for the crop and sowing date. Do not invent crop requirements."
        ),
        fallback=assessment + " Which crop are you considering?",
    )


def _max_dry_streak(days: Sequence[dict]) -> int:
    best = 0
    current = 0
    for day in days:
        rain = day.get("precipitation_sum")
        if rain is None or rain < 1.0:
            current += 1
            best = max(best, current)
        else:
            current = 0
    return best


def _agriculture_analysis(
    request: ChatRequest, bundle: dict, slots: Slots, location: str
) -> Analysis:
    crop: Optional[CropRequirement] = get_crop(slots.crops[0]) if slots.crops else None
    if crop is None:
        if slots.unknown_crop:
            return _crop_unknown_analysis(request, bundle, slots, location, slots.unknown_crop)
        return _crop_missing_analysis(request, bundle, location)

    date_range = slots.date_range or _default_range(7)
    days, select_note = _select_days(bundle, date_range, 7)
    if not days:
        return _unavailable_analysis(
            request, "agriculture", location, "No daily forecast data is available."
        )

    window_label = f"{days[0].get('date')} to {days[-1].get('date')}"
    mins = [day.get("min_temp") for day in days if day.get("min_temp") is not None]
    maxs = [day.get("max_temp") for day in days if day.get("max_temp") is not None]
    window_min = min(mins) if mins else None
    window_max = max(maxs) if maxs else None
    mean_temps = [
        ((day.get("min_temp") or 0.0) + (day.get("max_temp") or 0.0)) / 2.0
        for day in days
        if day.get("min_temp") is not None and day.get("max_temp") is not None
    ]
    mean_temp = sum(mean_temps) / len(mean_temps) if mean_temps else None

    rain_total = sum((day.get("precipitation_sum") or 0.0) for day in days)
    rain_days = sum(1 for day in days if (day.get("precipitation_sum") or 0.0) >= 1.0)
    heavy_days = [
        day
        for day in days
        if (day.get("precipitation_sum") or 0.0) >= crop.heavy_rain_mm
    ]
    dry_streak = _max_dry_streak(days)
    rain_need = crop.weekly_rain_min_mm * (len(days) / 7.0)
    et0_values = [day.get("et0") for day in days if day.get("et0") is not None]
    et0_total = sum(et0_values) if et0_values else None

    soil_values = [
        hour.get("soil_moisture")
        for hour in (bundle.get("hourly") or [])
        if hour.get("soil_moisture") is not None
    ]
    soil_moisture = sum(soil_values) / len(soil_values) if soil_values else None

    irrigation_known = bool(slots.irrigation)
    irrigation_available = bool(slots.irrigation) and "no irrigation" not in slots.irrigation.lower() and "rainfed" not in slots.irrigation.lower()

    cold_stress = window_min is not None and window_min < crop.temp_abs_min_c
    severe_cold = window_min is not None and window_min <= crop.temp_abs_min_c - 3
    heat_stress = window_max is not None and window_max > crop.temp_abs_max_c
    severe_heat = window_max is not None and window_max >= crop.temp_abs_max_c + 3
    frost_risk = crop.frost_sensitive and window_min is not None and window_min <= 2.0
    below_optimal = mean_temp is not None and mean_temp < crop.temp_optimal_min_c
    above_optimal = mean_temp is not None and mean_temp > crop.temp_optimal_max_c
    water_deficit = rain_total < rain_need
    water_excess = bool(heavy_days) or rain_total > max(rain_need * 2.5, rain_need + 40.0)

    points = 0
    if cold_stress:
        points += 2 if severe_cold else 1
    if heat_stress:
        points += 2 if severe_heat else 1
    if water_deficit:
        if not irrigation_available:
            if irrigation_known:
                # Explicitly rainfed / no irrigation: rainfall is the only supply.
                points += 2
            else:
                # Irrigation availability is unknown, so flag the deficit but do
                # not assume the worst.
                points += 1
    if water_excess:
        points += 1
    if dry_streak >= 4:
        points += 1
    if frost_risk:
        points += 1
    if (below_optimal or above_optimal) and not (cold_stress or heat_stress):
        points += 1

    if points == 0:
        rating = "likely suitable"
        rating_detail = "the forecast broadly matches the crop's documented screening ranges"
    elif points <= 2:
        rating = "marginally suitable"
        rating_detail = "the forecast is only a partial match and at least one factor needs management"
    else:
        rating = "a poor weather match"
        rating_detail = "several forecast factors conflict with the crop's broad requirements"

    reasons = []
    if cold_stress:
        reasons.append(
            f"minimum temperatures near {_fmt(window_min, '°C')} are below the crop's "
            f"approximate cold limit ({crop.temp_abs_min_c:g}°C)"
        )
    if heat_stress:
        reasons.append(
            f"maximum temperatures near {_fmt(window_max, '°C')} exceed the crop's "
            f"approximate heat limit ({crop.temp_abs_max_c:g}°C)"
        )
    if water_deficit:
        reasons.append(
            f"rainfall is about {_fmt(rain_total, ' mm', 1)} against an approximate "
            f"{_fmt(rain_need, ' mm', 0)} needed for the window"
        )
    if water_excess:
        reasons.append("heavy-rain days could cause waterlogging")
    if dry_streak >= 4:
        reasons.append(f"a {dry_streak}-day dry spell is forecast")
    if frost_risk:
        reasons.append("frost is possible and this crop is frost-sensitive")
    if not reasons:
        reasons.append("no major temperature or water red flags were found in the forecast")

    assessment = (
        f"**Weather-based screening for {crop.name} over {window_label}: {rating}.** "
        + "; ".join(reasons)
        + ". "
        + rating_detail.capitalize()
        + ". Weather alone does not determine crop suitability: soil, variety, irrigation "
        + "and management also matter, so treat this as a screening indication, not a guarantee."
    )
    if select_note:
        assessment += " " + select_note

    evidence = [_current_evidence(bundle)]
    evidence.append(
        EvidenceItem(
            label="Window",
            value=f"{len(days)} day(s)",
            detail=window_label + (f" — {select_note}" if select_note else ""),
        )
    )
    evidence.append(
        EvidenceItem(
            label="Temperature",
            value=(
                f"{_fmt(window_min, '°C')}–{_fmt(window_max, '°C')}"
                if window_min is not None and window_max is not None
                else "unavailable"
            ),
            detail=(
                f"Window mean {_fmt(mean_temp, '°C')}; crop's approximate optimal "
                f"{crop.temp_optimal_min_c:g}–{crop.temp_optimal_max_c:g}°C."
            ),
        )
    )
    evidence.append(
        EvidenceItem(
            label="Rainfall",
            value=f"{_fmt(rain_total, ' mm', 1)} total",
            detail=(
                f"Approx. {_fmt(rain_need, ' mm', 0)} needed for {len(days)} day(s); "
                f"rain on {rain_days}/{len(days)} day(s)."
            ),
        )
    )
    evidence.append(
        EvidenceItem(
            label="Dry spell",
            value=f"{dry_streak} consecutive day(s)",
            detail="Defined here as daily rainfall below 1 mm.",
        )
    )
    evidence.append(
        EvidenceItem(
            label="Heavy rain",
            value=f"{len(heavy_days)} day(s)",
            detail=f"Daily total at or above {crop.heavy_rain_mm:g} mm for this crop screen.",
        )
    )
    evidence.append(
        EvidenceItem(
            label="Soil moisture (model)",
            value=(
                f"{_fmt(soil_moisture, ' m³/m³', 2)}"
                if soil_moisture is not None
                else "Unavailable"
            ),
            detail=(
                "0–7 cm forecast-model estimate; this is not a soil test."
                if soil_moisture is not None
                else "The forecast model did not provide soil moisture for this location."
            ),
        )
    )
    if et0_total is not None:
        evidence.append(
            EvidenceItem(
                label="Reference ET0",
                value=f"{_fmt(et0_total, ' mm', 1)}",
                detail="Forecast reference evapotranspiration over the window (irrigation context).",
            )
        )

    risks: List[RiskItem] = []
    if cold_stress:
        risks.append(
            RiskItem(
                level="high" if severe_cold else "moderate",
                title="Cold stress",
                detail=(
                    f"Minimum {_fmt(window_min, '°C')} vs the crop's approximate cold limit "
                    f"{crop.temp_abs_min_c:g}°C."
                ),
            )
        )
    if heat_stress:
        risks.append(
            RiskItem(
                level="high" if severe_heat else "moderate",
                title="Heat stress",
                detail=(
                    f"Maximum {_fmt(window_max, '°C')} vs the crop's approximate heat limit "
                    f"{crop.temp_abs_max_c:g}°C."
                ),
            )
        )
    if frost_risk:
        risks.append(
            RiskItem(
                level="high" if (window_min is not None and window_min <= -2) else "moderate",
                title="Frost risk",
                detail=f"Low of {_fmt(window_min, '°C')} with a frost-sensitive crop.",
            )
        )
    if water_deficit:
        risks.append(
            RiskItem(
                level="moderate" if not irrigation_available else "low",
                title="Water deficit likely",
                detail=(
                    f"Forecast rain {_fmt(rain_total, ' mm', 1)} vs an approximate "
                    f"{_fmt(rain_need, ' mm', 0)} need. "
                    + (
                        "Irrigation would be needed to cover the gap."
                        if not irrigation_available
                        else "Use the available irrigation to cover the gap."
                    )
                ),
            )
        )
    if water_excess:
        risks.append(
            RiskItem(
                level="moderate",
                title="Heavy rain / waterlogging",
                detail=(
                    f"{len(heavy_days)} day(s) reach the crop's {crop.heavy_rain_mm:g} mm "
                    "heavy-rain screen; low-lying fields may stay wet."
                ),
            )
        )
    if dry_streak >= 4:
        risks.append(
            RiskItem(
                level="moderate",
                title="Dry spell",
                detail=f"{dry_streak} consecutive day(s) with less than 1 mm of rain.",
            )
        )
    if soil_moisture is not None and soil_moisture < 0.10:
        risks.append(
            RiskItem(
                level="low",
                title="Low model soil moisture",
                detail=(
                    f"Average 0–7 cm soil moisture is about {_fmt(soil_moisture, ' m³/m³', 2)}. "
                    "This is a model estimate, not a soil test; confirm before irrigating."
                ),
            )
        )
    if below_optimal or above_optimal:
        risks.append(
            RiskItem(
                level="low",
                title="Thermal mismatch",
                detail=(
                    f"Window mean {_fmt(mean_temp, '°C')} is outside the crop's approximate "
                    f"optimal {crop.temp_optimal_min_c:g}–{crop.temp_optimal_max_c:g}°C."
                ),
            )
        )

    precautions = [
        "Confirm soil type, pH and nutrient status with a soil test before sowing.",
        "Use a locally adapted variety and the recommended planting method for your area.",
    ]
    if water_deficit:
        precautions.append(
            "Plan irrigation; rainfall alone is unlikely to meet the crop's approximate water need."
            if not irrigation_available
            else "Use the available irrigation to cover the rainfall gap."
        )
    if water_excess:
        precautions.append(
            "Provide drainage and avoid low-lying fields; delay sowing if heavy rain is imminent."
        )
    if cold_stress or frost_risk:
        precautions.append(
            "Delay sowing or protect seedlings if cold or frost is forecast for your area."
        )
    if heat_stress:
        precautions.append("Use mulch, shade and early/late irrigation to reduce heat stress.")
    precautions.append("Re-check the forecast closer to sowing and consult local extension advice.")

    missing_info = []
    followups = []
    if not date_range.explicit:
        missing_info.append("sowing_date")
        followups.append("When do you plan to sow?")
    if not slots.soil_type:
        missing_info.append("soil_type")
        followups.append("What is your soil type (sandy, clay, loam)?")
    if not slots.irrigation:
        missing_info.append("irrigation")
        followups.append("Do you have irrigation available?")
    missing_info.extend(["crop_variety", "planting_method"])
    followups.append("Which variety and planting method are you using?")

    data_scope = (
        f"Weather-based screening for {location}. Soil properties, variety and management "
        "are not measured; this is not a substitute for local agronomic advice."
    )
    llm_lines = [
        f"Location: {location}",
        f"Crop: {crop.name} ({crop.summary()})",
        f"Window: {window_label} ({len(days)} forecast days)",
        f"Assessment: {assessment}",
        "Evidence:",
    ]
    llm_lines.extend(f"- {e.label}: {e.value} ({e.detail})" for e in evidence)
    if risks:
        llm_lines.append("Risks:")
        llm_lines.extend(f"- {r.level}: {r.title} — {r.detail}" for r in risks)
    llm_lines.append("Precautions:")
    llm_lines.extend(f"- {p}" for p in precautions)
    llm_lines.append(f"Missing information: {', '.join(missing_info)}")
    llm_lines.append(f"Scope: {data_scope}")
    llm_lines.append(f"Official alerts: {OFFICIAL_ALERTS_NOTE}")
    llm_lines.append(f"Crop note: {crop.notes}")

    fallback = (
        assessment
        + (f" Main risk: {risks[0].title}." if risks else "")
        + f" {precautions[0]}"
    )

    return Analysis(
        intent="agriculture",
        assessment=assessment,
        evidence=evidence,
        risks=risks,
        precautions=precautions,
        missing_info=missing_info,
        followups=followups,
        data_scope=data_scope,
        official_alerts=OFFICIAL_ALERTS_NOTE,
        thresholds_note=(
            "Crop temperature/water ranges are broad screening values, not "
            "variety-specific guarantees. Local agronomic advice takes precedence."
        ),
        llm_data="\n".join(llm_lines),
        fallback=fallback,
    )


def _travel_analysis(
    request: ChatRequest, bundle: dict, slots: Slots, location: str
) -> Analysis:
    date_range = slots.date_range or _default_range(3)
    days, select_note = _select_days(bundle, date_range, 3)
    if not days:
        return _unavailable_analysis(
            request, "travel", location, "No daily forecast data is available."
        )

    per_day: List[Tuple[dict, List[RiskFinding]]] = []
    for day in days:
        findings = _combined_findings(bundle, day)
        per_day.append((day, findings))

    def score(entry: Tuple[dict, List[RiskFinding]]) -> Tuple[int, float]:
        day, findings = entry
        total = sum(level_rank(f.level) for f in findings)
        rain_prob = day.get("precipitation_probability") or 0.0
        return total, float(rain_prob)

    best_day, best_findings = min(per_day, key=score)
    worst_day, worst_findings = max(per_day, key=score)

    best_label = " ".join(
        part for part in [best_day.get("weekday"), best_day.get("date")] if part
    )
    worst_label = " ".join(
        part for part in [worst_day.get("weekday"), worst_day.get("date")] if part
    )
    window_label = f"{days[0].get('date')} to {days[-1].get('date')}"
    worst_level_value = worst_level([f.level for _, findings in per_day for f in findings])
    worst_titles = _titles(worst_findings, limit=3)

    assessment = (
        f"**Travel weather assessment for {location} over {window_label} (destination only).** "
        f"The lowest weather risk is on **{best_label}**: {best_day.get('condition') or 'unknown'}, "
        f"{_fmt(best_day.get('min_temp'), '°C')}–{_fmt(best_day.get('max_temp'), '°C')}, "
        f"rain chance {_fmt(best_day.get('precipitation_probability'), '%', 0)}. "
    )
    if worst_level_value == "high":
        assessment += (
            f"**{worst_label}** carries the highest risk ({worst_titles or 'severe weather'}). "
            "Consider shifting or delaying travel if that day is essential. "
        )
    elif worst_level_value == "moderate":
        assessment += (
            f"**{worst_label}** has some weather concerns ({worst_titles or 'rain/wind'}), "
            "so allow extra time and keep a flexible plan. "
        )
    else:
        assessment += "No high-impact weather is flagged for the window by the screening rules. "
    assessment += (
        "I cannot guarantee that travel is safe; forecasts change and I have not analysed "
        "the route or official warnings. Check local official warnings and transport updates "
        "before departure."
    )
    if select_note:
        assessment += " " + select_note

    evidence = [_current_evidence(bundle)]
    evidence.extend(_day_evidence(day) for day in days)

    risks = _risk_items_for_days(per_day, max_per_day=2, max_total=8)
    if not date_range.explicit:
        risks.append(
            RiskItem(
                level="info",
                title="Travel dates not specified",
                detail=(
                    "A preliminary window was used. Exact travel dates would make the "
                    "day-by-day comparison more useful."
                ),
            )
        )
    if worst_level_value == "high" and not any(r.level == "high" for r in risks):
        risks.append(
            RiskItem(
                level="high",
                title=f"{worst_label}: high-impact weather",
                detail=worst_titles or "Severe weather is possible.",
            )
        )

    precautions = [
        "Check official local weather warnings and road/transport updates before departure.",
        "Avoid travelling during thunderstorms, heavy rain or very strong gusts; allow extra time.",
        "Carry rain protection, water and a charged phone, and keep a plan to delay or shelter.",
        "For flights or trains, check operator updates for delays or cancellations.",
    ]

    missing_info = []
    followups = []
    if not date_range.explicit:
        missing_info.append("travel_dates")
        followups.append("What dates are you travelling (start and end)?")
    if slots.destination:
        followups.append(
            f"I assessed your selected location ({location}), not {slots.destination}. "
            "If that is the destination, change the dashboard location and ask again."
        )
        missing_info.append("destination_location")
    if re.search(r"\b(route|road|drive|driving|waypoint|origin)\b", request.message, re.I):
        missing_info.append("route_analysis")
        followups.append(
            "This MVP covers destination weather only; for route conditions, check official "
            "road/transport updates and local warnings."
        )

    scope = (
        f"Destination only: {location}. Route, waypoints, origin and transport mode are "
        "NOT analysed. No official alert source is integrated."
    )
    if slots.destination:
        scope += (
            f" You mentioned '{slots.destination}', but this answer uses {location}."
        )
    if select_note:
        scope += " " + select_note

    llm_lines = [
        f"Location (destination): {location}",
        f"Window: {window_label} ({len(days)} forecast days)",
        f"Assessment: {assessment}",
        f"Best day: {best_label}",
        f"Highest-risk day: {worst_label} ({worst_level_value})",
        "Daily evidence:",
    ]
    llm_lines.extend(f"- {e.label}: {e.value} ({e.detail})" for e in evidence)
    if risks:
        llm_lines.append("Risks:")
        llm_lines.extend(f"- {r.level}: {r.title} — {r.detail}" for r in risks)
    llm_lines.append("Precautions:")
    llm_lines.extend(f"- {p}" for p in precautions)
    llm_lines.append(f"Missing information: {', '.join(missing_info) or 'none'}")
    llm_lines.append(f"Scope: {scope}")
    llm_lines.append(f"Official alerts: {OFFICIAL_ALERTS_NOTE}")

    fallback = (
        assessment
        + (f" Highest-risk day: {worst_label}." if worst_level_value != "info" else "")
        + f" {precautions[0]}"
    )

    return Analysis(
        intent="travel",
        assessment=assessment,
        evidence=evidence,
        risks=risks,
        precautions=precautions,
        missing_info=missing_info,
        followups=followups,
        data_scope=scope,
        official_alerts=OFFICIAL_ALERTS_NOTE,
        thresholds_note=COMMON_DISCLAIMER,
        llm_data="\n".join(llm_lines),
        fallback=fallback,
    )


def _activity_analysis(
    request: ChatRequest, bundle: dict, slots: Slots, location: str, intent: str
) -> Analysis:
    if slots.activity and slots.activity_label:
        activity_key, activity_label = slots.activity, slots.activity_label
    elif intent == "weather_risk":
        activity_key, activity_label = "generic", "your area"
    else:
        activity_key, activity_label = "generic", "outdoor activity"

    date_range = slots.date_range or _default_range(3)
    days, select_note = _select_days(bundle, date_range, 3)
    if not days:
        return _unavailable_analysis(
            request, intent, location, "No daily forecast data is available."
        )

    per_day: List[Tuple[dict, List[RiskFinding]]] = []
    for day in days:
        per_day.append((day, _combined_findings(bundle, day)))

    all_findings = dedupe_findings([f for _, findings in per_day for f in findings])
    worst = worst_level([f.level for f in all_findings])
    window_label = f"{days[0].get('date')} to {days[-1].get('date')}"
    notable = [f for f in all_findings if f.level in {"high", "moderate"}]
    notable_titles = _titles(notable, limit=4)

    if worst == "high":
        assessment = (
            f"**High-impact weather is flagged for {activity_label} over {window_label}.** "
            f"Key concerns: {notable_titles or 'severe weather'}. Consider rescheduling or "
            "choosing an indoor alternative. This is a forecast screening, not an official warning."
        )
    elif worst == "moderate":
        assessment = (
            f"**Some weather hazards are flagged for {activity_label} over {window_label}.** "
            f"Key concerns: {notable_titles or 'rain or wind'}. The activity may still be "
            "possible with precautions, but monitor updates and keep a flexible plan."
        )
    else:
        assessment = (
            f"**No high-impact weather hazards are flagged for {activity_label} over {window_label}.** "
            "The screening rules did not find heavy rain, damaging wind, thunderstorm, heat or "
            "frost signals. That does not guarantee comfortable or safe conditions; re-check "
            "the forecast before you go."
        )
    if _asks_official_alerts(request.message):
        assessment += (
            " I cannot verify official alerts because no verified official alert source is "
            "integrated; check your local meteorological service."
        )
    if select_note:
        assessment += " " + select_note

    evidence = [_current_evidence(bundle)]
    evidence.extend(_day_evidence(day) for day in days)

    risks = _risk_items_for_days(per_day, max_per_day=2, max_total=8)
    if _asks_official_alerts(request.message):
        risks.append(
            RiskItem(
                level="info",
                title="Official alerts not available",
                detail=(
                    "No verified official weather-alert source is integrated. Open-Meteo forecast "
                    "data is not an official warning."
                ),
            )
        )
    if not date_range.explicit:
        risks.append(
            RiskItem(
                level="info",
                title="Date not specified",
                detail="A preliminary 3-day window was used; confirm the exact date or window.",
            )
        )

    precautions = activity_precautions(activity_key)
    precautions.append("Re-check the forecast shortly before you start and keep an indoor backup.")

    missing_info = []
    followups = []
    if intent == "activity" and not slots.activity:
        missing_info.append("activity")
        followups.append("What activity are you planning?")
    if not date_range.explicit:
        missing_info.append("activity_date")
        followups.append("Which date or window are you planning for?")
    if activity_key in {"construction", "event"}:
        followups.append("Do you have a covered or indoor backup option?")
    if not followups:
        followups.append("Would you like me to compare alternative days?")

    scope = (
        f"Forecast screening for {location}. It covers weather at this location only; "
        "route, venue microclimate and official alerts are not included."
    )
    if select_note:
        scope += " " + select_note

    llm_lines = [
        f"Location: {location}",
        f"Activity: {activity_label}",
        f"Window: {window_label} ({len(days)} forecast days)",
        f"Assessment: {assessment}",
        "Evidence:",
    ]
    llm_lines.extend(f"- {e.label}: {e.value} ({e.detail})" for e in evidence)
    if risks:
        llm_lines.append("Risks:")
        llm_lines.extend(f"- {r.level}: {r.title} — {r.detail}" for r in risks)
    llm_lines.append("Precautions:")
    llm_lines.extend(f"- {p}" for p in precautions)
    llm_lines.append(f"Missing information: {', '.join(missing_info) or 'none'}")
    llm_lines.append(f"Scope: {scope}")
    llm_lines.append(f"Official alerts: {OFFICIAL_ALERTS_NOTE}")

    fallback = (
        assessment
        + (f" Main concern: {notable[0].title}." if notable else "")
        + f" {precautions[0]}"
    )

    return Analysis(
        intent=intent,
        assessment=assessment,
        evidence=evidence,
        risks=risks,
        precautions=precautions,
        missing_info=missing_info,
        followups=followups,
        data_scope=scope,
        official_alerts=OFFICIAL_ALERTS_NOTE,
        thresholds_note=COMMON_DISCLAIMER,
        llm_data="\n".join(llm_lines),
        fallback=fallback,
    )


def _unavailable_analysis(
    request: ChatRequest, intent: str, location: str, reason: str
) -> Analysis:
    reason_clean = (reason or "The weather service did not return usable data.").strip().rstrip(".")
    assessment = (
        f"Live weather data for {location} is unavailable right now ({reason_clean}), so I "
        f"can't give a grounded {intent.replace('_', ' ')} assessment. I have not estimated "
        "or invented any values. Please retry shortly, or check the Dashboard and official "
        "local forecasts in the meantime."
    )
    return Analysis(
        intent=intent,
        assessment=assessment,
        evidence=[],
        risks=[
            RiskItem(
                level="info",
                title="Live weather data unavailable",
                detail=reason or "The weather service did not return usable data.",
            )
        ],
        precautions=[
            "Retry in a moment; the weather service may be temporarily unavailable.",
            "Check the Dashboard and official local forecasts before making a decision.",
        ],
        missing_info=[],
        followups=["Would you like me to try again?"],
        data_scope=(
            "No live forecast data was retrieved for this answer. No weather values, alerts "
            "or route conditions have been estimated."
        ),
        official_alerts=OFFICIAL_ALERTS_NOTE,
        thresholds_note="",
        llm_data=(
            f"Location: {location}\nNo live weather data is available. Reason: {reason}.\n"
            "Tell the user data is unavailable and do not invent any values."
        ),
        fallback=assessment,
    )


# ---------------------------------------------------------------------------
# Request-slot merging
# ---------------------------------------------------------------------------

def _canonical_activity(value: str) -> Tuple[str, str]:
    from intents import detect_activity  # local import to avoid a cycle at import time

    found = detect_activity(value or "")
    if found:
        return found
    cleaned = (value or "outdoor activity").strip()
    key = cleaned.lower().replace(" ", "_")
    return key, cleaned


def _merge_request_slots(slots: Slots, request: ChatRequest, intent: str) -> None:
    if request.crop:
        found = find_crops(request.crop)
        if found:
            slots.crops = [crop.key for crop in found]
            slots.unknown_crop = None
        else:
            slots.unknown_crop = request.crop.strip()

    if request.soil_type:
        slots.soil_type = request.soil_type.strip()
    if request.irrigation:
        slots.irrigation = request.irrigation.strip()
    if request.destination:
        slots.destination = request.destination.strip()
    if request.origin:
        slots.origin = request.origin.strip()
    if request.travel_mode:
        slots.travel_mode = request.travel_mode.strip()
    if request.vehicle:
        slots.vehicle = request.vehicle
    if request.departure_time:
        slots.departure_time = request.departure_time
        slots.departure_explicit = True
        slots.departure_note = "Departure time supplied by the user."
    if request.travel_dates:
        parsed_dates: List[DateRange] = []
        for value in request.travel_dates:
            parsed = parse_iso_range(value, value)
            if parsed:
                parsed_dates.append(parsed)
        if parsed_dates:
            slots.travel_dates = parsed_dates
            slots.compare_dates = len(parsed_dates) >= 2
            slots.date_range = parsed_dates[0]
    if request.activity:
        slots.activity, slots.activity_label = _canonical_activity(request.activity)

    if intent == "agriculture" and request.sowing_date:
        parsed = parse_iso_range(request.sowing_date, request.sowing_date)
        if parsed:
            slots.date_range = parsed
    elif intent == "travel" and (request.travel_start or request.travel_end):
        parsed = parse_iso_range(request.travel_start, request.travel_end)
        if parsed:
            slots.date_range = parsed
    elif intent in {"activity", "weather_risk"} and request.activity_date:
        parsed = parse_iso_range(request.activity_date, request.activity_date)
        if parsed:
            slots.date_range = parsed


# ---------------------------------------------------------------------------
# LLM narration
# ---------------------------------------------------------------------------

def _is_road_travel(intent: str, slots: Slots) -> bool:
    if intent != "travel":
        return False
    if (slots.travel_mode or "").lower() in {"flight", "train"}:
        return False
    if slots.road_requested:
        return True
    if (slots.vehicle or "").lower() in {"car", "motorcycle", "bus"}:
        return True
    return bool(slots.origin and slots.destination)


def _road_location_label(request: ChatRequest, route: Optional[RoadRouteAnalysis]) -> str:
    if route and route.origin and route.destination:
        origin = route.origin.display_name or route.origin.name
        destination = route.destination.display_name or route.destination.name
        if origin and destination:
            return f"{origin} → {destination}"
    return _location_label(request, None)


def _system_prompt(intent: str, road: bool = False) -> str:
    base = (
        "You are WeatherGPT, a weather-focused decision assistant. Use ONLY the supplied "
        "weather analysis. Never invent forecast values, official alerts, soil properties, "
        "route conditions, crop yields or safety guarantees. Write 2-4 concise sentences. "
        "Bold is allowed; do not use headings or bullet lists. Use metric units. Mention "
        "one or two concrete values from the evidence, state the main risk or limitation, "
        "and give one practical precaution. If missing information is listed, end with the "
        "single most useful follow-up question. Do not repeat the analysis word-for-word."
    )
    if intent == "agriculture":
        return base + (
            " This is weather-based screening, not a guarantee of crop suitability. Weather "
            "alone does not determine suitability; mention soil, irrigation or variety limits "
            "where relevant. Do not give variety-specific or pesticide advice."
        )
    if intent == "travel":
        if road:
            return base + (
                " This is road-travel weather screening based on sampled route points, not "
                "continuous route coverage. Say 'lower risk', never 'safe'. Do not claim "
                "traffic, road closures, landslides, accidents, road-surface conditions or "
                "official warnings are included. State that OSRM duration is an estimate and "
                "that vehicle-specific restrictions/timing are not verified. If the analysis "
                "compared departure windows, present the suggested window as screening-based. "
                "Recommend checking official local weather and road updates."
            )
        return base + (
            " Do not guarantee safety. Say 'lower risk', never 'safe'. State that the analysis "
            "covers the destination only, not the route, and recommend checking official local "
            "warnings and transport updates before departure."
        )
    if intent in {"activity", "weather_risk"}:
        return base + (
            " Do not present the app's thresholds as official standards. State that official "
            "alerts are not integrated and recommend checking local official warnings. Never "
            "guarantee that conditions are safe."
        )
    return base + " Answer the weather question directly and stay concise."


def _build_messages(
    request: ChatRequest, intent_res: IntentResult, analysis: Analysis, location: str
) -> List[dict]:
    user_content = (
        f"Location: {location}\n"
        f"Detected intent: {intent_res.intent} (confidence {intent_res.confidence:.2f})\n"
        f"User question: {request.message}\n\n"
        f"Grounded analysis (do not invent beyond this):\n{analysis.llm_data}\n\n"
        "Write the answer for the user now."
    )
    messages: List[dict] = []
    for message in request.history[-8:]:
        if message.role in {"user", "assistant"}:
            messages.append(
                {"role": message.role, "content": message.content[:1500]}
            )
    messages.append({"role": "user", "content": user_content})
    return messages


async def call_llm(system_prompt: str, messages: List[dict]) -> str:
    """Call Groq in a worker thread so the FastAPI event loop is not blocked."""
    from groq import Groq

    client = Groq(api_key=GROQ_API_KEY)

    def _run() -> str:
        completion = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[{"role": "system", "content": system_prompt}] + messages,
            temperature=0.3,
            max_tokens=450,
        )
        return (completion.choices[0].message.content or "").strip()

    return await asyncio.to_thread(_run)


async def _narrate(
    request: ChatRequest,
    intent_res: IntentResult,
    analysis: Analysis,
    location: str,
    has_weather: bool,
) -> Tuple[str, bool]:
    """Return (narrative, degraded). Degraded means a deterministic fallback."""
    if not has_weather:
        return analysis.fallback, True
    if not GROQ_API_KEY:
        return (
            analysis.fallback
            + " (AI narration is unavailable because the backend has no Groq key; "
            "this is the data-based assessment.)"
        ), True

    system_prompt = _system_prompt(
        intent_res.intent, road=analysis.route is not None
    )
    messages = _build_messages(request, intent_res, analysis, location)
    try:
        text = await call_llm(system_prompt, messages)
        if not text:
            raise ValueError("empty LLM response")
        return text, False
    except Exception as exc:  # noqa: BLE001 - degrade gracefully, never leak secrets
        print(f"Groq narration failed (falling back to deterministic answer): {exc}")
        return (
            analysis.fallback
            + " (AI narration is temporarily unavailable; this is the data-based assessment.)"
        ), True


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def _friendly_error(exc: Exception) -> str:
    detail = getattr(exc, "detail", None)
    if detail:
        return str(detail)
    return "Live weather data could not be retrieved."


async def analyze_chat(request: ChatRequest) -> ChatResponse:
    history = list(request.history or [])
    user_history = [message.content for message in history if message.role == "user"]

    intent_res = classify_intent(request.message, user_history)
    slots = extract_slots(request.message, history)
    _merge_request_slots(slots, request, intent_res.intent)

    if _is_road_travel(intent_res.intent, slots):
        selected_location = _location_label(request, None)
        try:
            road_result = await analyze_road_travel(request, slots)
            analysis = Analysis(
                intent="travel",
                assessment=road_result.assessment,
                evidence=road_result.evidence,
                risks=road_result.risks,
                precautions=road_result.precautions,
                missing_info=road_result.missing_info,
                followups=road_result.followups,
                data_scope=road_result.data_scope,
                official_alerts=road_result.official_alerts,
                thresholds_note=road_result.thresholds_note,
                llm_data=road_result.llm_data,
                fallback=road_result.fallback,
                route=road_result.route,
            )
        except Exception as exc:  # noqa: BLE001 - never fail the chat endpoint
            analysis = _unavailable_analysis(
                request,
                "travel",
                selected_location,
                _friendly_error(exc),
            )
            analysis.assessment = (
                "I could not complete the road-route analysis right now ("
                + _friendly_error(exc)
                + "). I have not invented a route, travel time or weather values. "
                "Please retry shortly."
            )
            analysis.fallback = analysis.assessment
            analysis.data_scope = "No road route or route weather was analysed."

        route = analysis.route
        location = _road_location_label(request, route)
        has_weather = bool(
            route
            and route.status in {"ok", "partial"}
            and any(
                waypoint.weather_status == "available" for waypoint in route.waypoints
            )
        )
        if has_weather:
            narrative, llm_degraded = await _narrate(
                request, intent_res, analysis, location, has_weather=True
            )
        else:
            narrative, llm_degraded = analysis.fallback, True
        degraded = llm_degraded or not has_weather
        structured = StructuredAnalysis(
            assessment=analysis.assessment,
            evidence=analysis.evidence,
            risks=analysis.risks,
            precautions=analysis.precautions,
            missing_info=analysis.missing_info,
            followups=analysis.followups,
            data_scope=analysis.data_scope,
            official_alerts=analysis.official_alerts,
            thresholds_note=analysis.thresholds_note,
            route=route,
        )
        notes: List[str] = []
        if route and route.horizon_note:
            notes.append(route.horizon_note)
        if route and route.status not in {"ok", "partial"}:
            notes.append(f"Road route status: {route.status}.")
        if (
            route
            and route.origin
            and route.origin.latitude is not None
            and route.origin.longitude is not None
        ):
            route_latitude = route.origin.latitude
            route_longitude = route.origin.longitude
        else:
            route_latitude = request.latitude
            route_longitude = request.longitude
        return ChatResponse(
            response=narrative,
            context={
                "latitude": request.latitude,
                "longitude": request.longitude,
                "location_name": request.location_name or location,
                "route_label": location,
                "model": GROQ_MODEL,
                "intent": intent_res.intent,
                "intent_confidence": intent_res.confidence,
                "intent_inherited": intent_res.inherited,
                "travel_type": "road",
                "route_provider": route.provider if route else "",
                "route_status": route.status if route else "analysis_failed",
                "origin": (
                    route.origin.display_name or route.origin.name
                    if route and route.origin
                    else None
                ),
                "destination": (
                    route.destination.display_name or route.destination.name
                    if route and route.destination
                    else None
                ),
                "vehicle": route.vehicle if route else (slots.vehicle or "unspecified"),
                "route_distance_km": route.distance_km if route else None,
                "route_duration_minutes": route.duration_minutes if route else None,
                "departure_time": route.departure_local if route else None,
                "suggested_departure_window": (
                    route.suggested_window.label
                    if route and route.suggested_window
                    else None
                ),
                "forecast_horizon_days": (
                    route.forecast_horizon_days if route else 0
                ),
                "sampled_waypoints": route.sampled_waypoint_count if route else 0,
                "weather_available": has_weather,
                "weather_error": None,
                "timezone": None,
                "fetched_at": None,
                "forecast_days": route.forecast_horizon_days if route else 0,
            },
            intent=intent_res.intent,
            intent_label="Road travel",
            confidence=intent_res.confidence,
            structured=structured,
            degraded=degraded,
            location={
                "name": location,
                "latitude": route_latitude,
                "longitude": route_longitude,
            },
            notes=notes,
        )

    has_location = not (
        abs(request.latitude) < 1e-9 and abs(request.longitude) < 1e-9
    )
    bundle: Optional[dict] = None
    weather_error: Optional[str] = None

    if has_location:
        try:
            bundle = await fetch_weather_bundle(
                request.latitude,
                request.longitude,
                name=request.location_name,
                hours=MAX_FORECAST_DAYS * 24,
                days=MAX_FORECAST_DAYS,
            )
        except Exception as exc:  # noqa: BLE001 - graceful degradation
            weather_error = _friendly_error(exc)
    else:
        weather_error = "No location coordinates were provided."

    location = _location_label(request, bundle)
    degraded = False

    needs_daily = intent_res.intent in {
        "agriculture",
        "travel",
        "activity",
        "weather_risk",
    }
    if bundle is None or (needs_daily and not (bundle.get("daily") or [])):
        analysis = _unavailable_analysis(
            request,
            intent_res.intent,
            location,
            weather_error or "No usable daily forecast data was returned.",
        )
        narrative = analysis.fallback
        degraded = True
    else:
        if intent_res.intent == "agriculture":
            analysis = _agriculture_analysis(request, bundle, slots, location)
        elif intent_res.intent == "travel":
            analysis = _travel_analysis(request, bundle, slots, location)
        elif intent_res.intent in {"activity", "weather_risk"}:
            analysis = _activity_analysis(
                request, bundle, slots, location, intent_res.intent
            )
        else:
            analysis = _general_analysis(request, bundle, slots, location)

        narrative, llm_degraded = await _narrate(
            request, intent_res, analysis, location, has_weather=True
        )
        degraded = llm_degraded

    structured = StructuredAnalysis(
        assessment=analysis.assessment,
        evidence=analysis.evidence,
        risks=analysis.risks,
        precautions=analysis.precautions,
        missing_info=analysis.missing_info,
        followups=analysis.followups,
        data_scope=analysis.data_scope,
        official_alerts=analysis.official_alerts,
        thresholds_note=analysis.thresholds_note,
        route=analysis.route,
    )

    notes: List[str] = []
    if weather_error:
        notes.append(weather_error)

    return ChatResponse(
        response=narrative,
        context={
            "latitude": request.latitude,
            "longitude": request.longitude,
            "location_name": location,
            "model": GROQ_MODEL,
            "intent": intent_res.intent,
            "intent_confidence": intent_res.confidence,
            "intent_inherited": intent_res.inherited,
            "weather_available": bundle is not None,
            "weather_error": weather_error,
            "timezone": (bundle or {}).get("timezone"),
            "fetched_at": (bundle or {}).get("fetched_at"),
            "forecast_days": len((bundle or {}).get("daily") or []),
        },
        intent=intent_res.intent,
        intent_label={
            "general_weather": "General weather",
            "agriculture": "Agriculture",
            "travel": "Travel",
            "activity": "Outdoor activity",
            "weather_risk": "Weather risk",
        }.get(intent_res.intent, "General weather"),
        confidence=intent_res.confidence,
        structured=structured,
        degraded=degraded,
        location={
            "name": location,
            "latitude": request.latitude,
            "longitude": request.longitude,
        },
        notes=notes,
    )
