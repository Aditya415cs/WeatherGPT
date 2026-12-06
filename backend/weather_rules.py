"""Transparent, configurable weather-risk screening rules.

These thresholds are **not** universal safety standards and are **not** official
warnings. They are conservative screening values for this MVP, kept in one place
so they can be tuned or replaced with locally validated thresholds. Every output
that uses them should state this limitation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional

COMMON_DISCLAIMER = (
    "Risk thresholds are configurable screening rules for this app, not official "
    "safety standards. Always check local official warnings and local advice."
)

THRESHOLDS = {
    # Rain (daily totals in mm, hourly intensity in mm/h)
    "daily_rain_moderate_mm": 25.0,
    "daily_rain_high_mm": 50.0,
    "daily_rain_chance_moderate_pct": 80.0,
    "hourly_rain_moderate_mm": 4.0,
    "hourly_rain_high_mm": 10.0,
    "hourly_rain_chance_pct": 80.0,
    # Wind (km/h)
    "gust_moderate_kmh": 50.0,
    "gust_high_kmh": 75.0,
    "wind_moderate_kmh": 40.0,
    "wind_high_kmh": 60.0,
    # Temperature (°C)
    "heat_moderate_c": 35.0,
    "heat_high_c": 40.0,
    "frost_moderate_c": 2.0,
    "frost_high_c": -2.0,
    # UV index
    "uv_moderate": 8.0,
    "uv_high": 11.0,
    # Visibility (metres)
    "visibility_moderate_m": 1000.0,
    "visibility_high_m": 200.0,
}

THUNDER_CODES = {95, 96, 99}
FOG_CODES = {45, 48}

LEVEL_RANK = {"info": 0, "low": 1, "moderate": 2, "high": 3}


@dataclass(frozen=True)
class RiskFinding:
    level: str
    title: str
    detail: str
    key: str = ""


def level_rank(level: str) -> int:
    return LEVEL_RANK.get((level or "info").lower(), 0)


def worst_level(levels: Iterable[str]) -> str:
    worst = "info"
    for level in levels:
        if level_rank(level) > level_rank(worst):
            worst = (level or "info").lower()
    return worst


def dedupe_findings(findings: Iterable[RiskFinding]) -> List[RiskFinding]:
    """Keep the highest-level finding per title (hourly data repeats a lot)."""
    best: dict[str, RiskFinding] = {}
    for finding in findings:
        key = finding.key or finding.title
        current = best.get(key)
        if current is None or level_rank(finding.level) > level_rank(current.level):
            best[key] = finding
    return sorted(best.values(), key=lambda f: (-level_rank(f.level), f.title))


def _fmt(value: Optional[float], unit: str = "", digits: int = 0) -> str:
    if value is None:
        return "—"
    if digits <= 0:
        return f"{value:.0f}{unit}"
    return f"{value:.{digits}f}{unit}"


def assess_day(day: dict) -> List[RiskFinding]:
    """Screen one daily forecast entry for weather hazards."""
    findings: List[RiskFinding] = []
    code = day.get("weathercode")
    try:
        code_int = int(code) if code is not None else None
    except (TypeError, ValueError):
        code_int = None

    rain = day.get("precipitation_sum")
    chance = day.get("precipitation_probability")
    gust = day.get("max_gust")
    wind = day.get("max_wind")
    tmax = day.get("max_temp")
    tmin = day.get("min_temp")
    uv = day.get("uv_index_max")

    if code_int in THUNDER_CODES:
        findings.append(
            RiskFinding(
                "high",
                "Thunderstorm risk",
                "The forecast includes a thunderstorm code; lightning and sudden "
                "gusts are possible.",
                "thunderstorm",
            )
        )

    if rain is not None and rain >= THRESHOLDS["daily_rain_high_mm"]:
        findings.append(
            RiskFinding(
                "high",
                "Heavy rainfall",
                f"Daily rainfall total is forecast around {_fmt(rain, ' mm', 1)} "
                f"(screening threshold {THRESHOLDS['daily_rain_high_mm']:g} mm).",
                "heavy_rain",
            )
        )
    elif rain is not None and rain >= THRESHOLDS["daily_rain_moderate_mm"]:
        findings.append(
            RiskFinding(
                "moderate",
                "Persistent rain",
                f"Daily rainfall total is forecast around {_fmt(rain, ' mm', 1)} "
                f"(screening threshold {THRESHOLDS['daily_rain_moderate_mm']:g} mm).",
                "heavy_rain",
            )
        )

    if (
        chance is not None
        and chance >= THRESHOLDS["daily_rain_chance_moderate_pct"]
        and (rain is None or rain >= 1.0)
    ):
        findings.append(
            RiskFinding(
                "moderate",
                "High rain probability",
                f"Rain probability is around {_fmt(chance, '%')}; wet conditions "
                "are likely at times.",
                "rain_chance",
            )
        )

    if gust is not None and gust >= THRESHOLDS["gust_high_kmh"]:
        findings.append(
            RiskFinding(
                "high",
                "Damaging wind gusts",
                f"Gusts may reach about {_fmt(gust, ' km/h', 0)} "
                f"(screening threshold {THRESHOLDS['gust_high_kmh']:g} km/h).",
                "wind_gust",
            )
        )
    elif gust is not None and gust >= THRESHOLDS["gust_moderate_kmh"]:
        findings.append(
            RiskFinding(
                "moderate",
                "Strong wind gusts",
                f"Gusts may reach about {_fmt(gust, ' km/h', 0)} "
                f"(screening threshold {THRESHOLDS['gust_moderate_kmh']:g} km/h).",
                "wind_gust",
            )
        )

    if wind is not None and wind >= THRESHOLDS["wind_high_kmh"]:
        findings.append(
            RiskFinding(
                "high",
                "Very windy",
                f"Sustained wind may reach about {_fmt(wind, ' km/h', 0)}.",
                "wind",
            )
        )
    elif wind is not None and wind >= THRESHOLDS["wind_moderate_kmh"]:
        findings.append(
            RiskFinding(
                "moderate",
                "Windy conditions",
                f"Sustained wind may reach about {_fmt(wind, ' km/h', 0)}.",
                "wind",
            )
        )

    if tmax is not None and tmax >= THRESHOLDS["heat_high_c"]:
        findings.append(
            RiskFinding(
                "high",
                "Extreme heat",
                f"Highs around {_fmt(tmax, '°C', 1)} "
                f"(screening threshold {THRESHOLDS['heat_high_c']:g}°C).",
                "heat",
            )
        )
    elif tmax is not None and tmax >= THRESHOLDS["heat_moderate_c"]:
        findings.append(
            RiskFinding(
                "moderate",
                "High heat",
                f"Highs around {_fmt(tmax, '°C', 1)} "
                f"(screening threshold {THRESHOLDS['heat_moderate_c']:g}°C).",
                "heat",
            )
        )

    if tmin is not None and tmin <= THRESHOLDS["frost_high_c"]:
        findings.append(
            RiskFinding(
                "high",
                "Hard freeze risk",
                f"Low around {_fmt(tmin, '°C', 1)} "
                f"(screening threshold {THRESHOLDS['frost_high_c']:g}°C).",
                "frost",
            )
        )
    elif tmin is not None and tmin <= THRESHOLDS["frost_moderate_c"]:
        findings.append(
            RiskFinding(
                "moderate",
                "Frost risk",
                f"Low around {_fmt(tmin, '°C', 1)} "
                f"(screening threshold {THRESHOLDS['frost_moderate_c']:g}°C).",
                "frost",
            )
        )

    if uv is not None and uv >= THRESHOLDS["uv_high"]:
        findings.append(
            RiskFinding(
                "high",
                "Very high UV",
                f"Maximum UV index around {_fmt(uv, '', 1)}; sunburn can happen quickly.",
                "uv",
            )
        )
    elif uv is not None and uv >= THRESHOLDS["uv_moderate"]:
        findings.append(
            RiskFinding(
                "moderate",
                "High UV",
                f"Maximum UV index around {_fmt(uv, '', 1)}.",
                "uv",
            )
        )

    if code_int in FOG_CODES:
        findings.append(
            RiskFinding(
                "moderate",
                "Fog / low visibility",
                "Fog is forecast; visibility may drop, which matters for driving.",
                "fog",
            )
        )

    return findings


def assess_hour(hour: dict) -> List[RiskFinding]:
    """Screen one hourly forecast entry for weather hazards."""
    findings: List[RiskFinding] = []
    code = hour.get("weathercode")
    try:
        code_int = int(code) if code is not None else None
    except (TypeError, ValueError):
        code_int = None

    rain = hour.get("precipitation")
    chance = hour.get("precipitation_probability")
    gust = hour.get("wind_gust")
    wind = hour.get("wind_speed")
    temp = hour.get("temperature")
    vis = hour.get("visibility")
    uv = hour.get("uv_index")
    label = str(hour.get("time") or "")

    if code_int in THUNDER_CODES:
        findings.append(
            RiskFinding(
                "high",
                "Thunderstorm at this hour",
                f"Thunderstorm conditions are forecast around {label}.",
                "thunderstorm",
            )
        )

    if rain is not None and rain >= THRESHOLDS["hourly_rain_high_mm"]:
        findings.append(
            RiskFinding(
                "high",
                "Intense hourly rain",
                f"About {_fmt(rain, ' mm', 1)} is forecast in the hour around {label}.",
                "heavy_rain",
            )
        )
    elif rain is not None and rain >= THRESHOLDS["hourly_rain_moderate_mm"]:
        findings.append(
            RiskFinding(
                "moderate",
                "Heavy hourly rain",
                f"About {_fmt(rain, ' mm', 1)} is forecast in the hour around {label}.",
                "heavy_rain",
            )
        )
    elif (
        chance is not None
        and chance >= THRESHOLDS["hourly_rain_chance_pct"]
        and (rain is None or rain >= 0.5)
    ):
        findings.append(
            RiskFinding(
                "moderate",
                "Likely rain at this hour",
                f"Rain probability is around {_fmt(chance, '%')} around {label}.",
                "rain_chance",
            )
        )

    if gust is not None and gust >= THRESHOLDS["gust_high_kmh"]:
        findings.append(
            RiskFinding(
                "high",
                "Damaging wind gusts",
                f"Gusts around {_fmt(gust, ' km/h', 0)} near {label}.",
                "wind_gust",
            )
        )
    elif gust is not None and gust >= THRESHOLDS["gust_moderate_kmh"]:
        findings.append(
            RiskFinding(
                "moderate",
                "Strong wind gusts",
                f"Gusts around {_fmt(gust, ' km/h', 0)} near {label}.",
                "wind_gust",
            )
        )

    if wind is not None and wind >= THRESHOLDS["wind_high_kmh"]:
        findings.append(
            RiskFinding(
                "high",
                "Very windy",
                f"Sustained wind around {_fmt(wind, ' km/h', 0)} near {label}.",
                "wind",
            )
        )
    elif wind is not None and wind >= THRESHOLDS["wind_moderate_kmh"]:
        findings.append(
            RiskFinding(
                "moderate",
                "Windy conditions",
                f"Sustained wind around {_fmt(wind, ' km/h', 0)} near {label}.",
                "wind",
            )
        )

    if temp is not None and temp >= THRESHOLDS["heat_high_c"]:
        findings.append(
            RiskFinding(
                "high",
                "Extreme heat",
                f"Temperature around {_fmt(temp, '°C', 1)} near {label}.",
                "heat",
            )
        )
    elif temp is not None and temp >= THRESHOLDS["heat_moderate_c"]:
        findings.append(
            RiskFinding(
                "moderate",
                "High heat",
                f"Temperature around {_fmt(temp, '°C', 1)} near {label}.",
                "heat",
            )
        )

    if temp is not None and temp <= THRESHOLDS["frost_high_c"]:
        findings.append(
            RiskFinding(
                "high",
                "Hard freeze risk",
                f"Temperature around {_fmt(temp, '°C', 1)} near {label}.",
                "frost",
            )
        )
    elif temp is not None and temp <= THRESHOLDS["frost_moderate_c"]:
        findings.append(
            RiskFinding(
                "moderate",
                "Frost risk",
                f"Temperature around {_fmt(temp, '°C', 1)} near {label}.",
                "frost",
            )
        )

    if vis is not None and vis < THRESHOLDS["visibility_high_m"]:
        findings.append(
            RiskFinding(
                "high",
                "Very low visibility",
                f"Visibility around {vis:.0f} m near {label}.",
                "visibility",
            )
        )
    elif vis is not None and vis < THRESHOLDS["visibility_moderate_m"]:
        findings.append(
            RiskFinding(
                "moderate",
                "Low visibility",
                f"Visibility around {vis:.0f} m near {label}.",
                "visibility",
            )
        )

    if uv is not None and uv >= THRESHOLDS["uv_high"]:
        findings.append(
            RiskFinding(
                "high",
                "Very high UV",
                f"UV index around {_fmt(uv, '', 1)} near {label}.",
                "uv",
            )
        )
    elif uv is not None and uv >= THRESHOLDS["uv_moderate"]:
        findings.append(
            RiskFinding(
                "moderate",
                "High UV",
                f"UV index around {_fmt(uv, '', 1)} near {label}.",
                "uv",
            )
        )

    if code_int in FOG_CODES:
        findings.append(
            RiskFinding(
                "moderate",
                "Fog / low visibility",
                f"Fog is forecast around {label}.",
                "fog",
            )
        )

    return findings


# --- Activity-specific precautions -----------------------------------------

ACTIVITY_PRECAUTIONS = {
    "hiking": [
        "Start early and share your route and expected return time.",
        "Carry layers, rain protection, water and a charged phone.",
        "Avoid exposed ridges and summits if thunderstorms are forecast.",
        "Turn back if wind, visibility or rain worsens.",
    ],
    "camping": [
        "Choose a sheltered pitch away from dead trees and flood-prone ground.",
        "Secure the tent and loose gear before strong winds arrive.",
        "Keep rain gear and a dry change of clothes accessible.",
    ],
    "sports": [
        "Schedule water breaks and watch for heat or lightning stoppages.",
        "Check the venue's lightning and heat safety policy.",
        "Have a covered shelter option if storms develop.",
    ],
    "running": [
        "Run earlier or later to avoid peak heat and UV.",
        "Carry water on longer runs and adjust pace in heat or wind.",
        "Avoid exposed routes during thunderstorms.",
    ],
    "cycling": [
        "Check wind direction and gusts before choosing a route.",
        "Use lights and allow extra braking distance in rain.",
        "Avoid riding during thunderstorms or very low visibility.",
    ],
    "gardening": [
        "Water deeply early in the morning if rain is insufficient.",
        "Protect frost-sensitive plants if a cold night is forecast.",
        "Secure loose pots, tools and covers before strong wind.",
    ],
    "construction": [
        "Secure loose materials, scaffolding and temporary structures before wind.",
        "Avoid work at height during strong gusts or thunderstorms.",
        "Plan concrete/paint work around rain and temperature limits.",
        "Check site-specific heat and lightning safety procedures.",
    ],
    "event": [
        "Have a rain plan and a covered backup space.",
        "Secure tents, signage and loose decor before wind.",
        "Provide shade and water if heat or UV is high.",
    ],
    "fishing": [
        "Avoid open water and exposed banks during thunderstorms.",
        "Check wind and visibility before launching.",
        "Tell someone your plans and carry a life jacket where appropriate.",
    ],
    "boating": [
        "Check wind, gust and storm forecasts before launching.",
        "Carry life jackets, a radio and a way to get weather updates.",
        "Stay ashore if thunderstorms or strong gusts are forecast.",
    ],
    "photography": [
        "Protect gear from rain and wind; carry a dry cloth and cover.",
        "Avoid exposed locations during thunderstorms.",
        "Use the forecast cloud cover and light to plan timing.",
    ],
    "kite": [
        "Avoid flying near power lines, roads and trees.",
        "Do not fly in thunderstorms or strong gusty wind.",
        "Choose an open space and stop if the wind becomes hard to control.",
    ],
    "generic": [
        "Check the forecast again shortly before you leave.",
        "Carry water, rain protection and sun protection as needed.",
        "Have a plan to move indoors if conditions worsen.",
    ],
}


def activity_precautions(activity_key: str | None) -> List[str]:
    if activity_key and activity_key in ACTIVITY_PRECAUTIONS:
        return list(ACTIVITY_PRECAUTIONS[activity_key])
    return list(ACTIVITY_PRECAUTIONS["generic"])
