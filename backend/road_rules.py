"""Vehicle-aware road-travel precautions.

These are practical, non-numeric precautions. They deliberately reuse the
existing weather-risk thresholds in ``weather_rules`` rather than inventing new
safety limits. Vehicle choice never changes the routing profile or claims that a
vehicle-specific road restriction has been checked.
"""

from __future__ import annotations

from typing import List

VEHICLE_LABELS = {
    "car": "Car",
    "motorcycle": "Motorcycle",
    "bus": "Bus",
    "unspecified": "Vehicle not specified",
}

VEHICLE_NOTES = {
    "car": (
        "Precautions are car-oriented. Vehicle-specific road restrictions, "
        "clearances and the OSRM duration estimate are not verified."
    ),
    "motorcycle": (
        "Precautions are motorcycle-oriented. Exposure to wind, rain and low "
        "visibility is higher; vehicle-specific restrictions and the OSRM "
        "duration estimate are not verified."
    ),
    "bus": (
        "Precautions are bus/coach-oriented. Large-vehicle restrictions, "
        "clearances, stops and the OSRM duration estimate are not verified."
    ),
    "unspecified": (
        "No vehicle was supplied, so these are generic road precautions. Tell me "
        "whether you are travelling by car, motorcycle or bus for vehicle-aware "
        "guidance."
    ),
}

ROAD_PRECAUTIONS = {
    "car": [
        "Check tyre condition, brakes, lights and washer fluid before leaving.",
        "Use headlights and allow extra following distance in rain or low visibility.",
        "Carry water, a charged phone and a plan to stop safely if conditions worsen.",
        "Check official local weather and road updates before departure.",
    ],
    "motorcycle": [
        "Wear a helmet and protective rain gear, and use lights in poor visibility.",
        "Reduce speed and allow extra braking distance on wet or slippery roads.",
        "Take breaks in strong wind and avoid exposed bridges or open stretches if gusts are high.",
        "Carry water, a charged phone and a plan to shelter if storms develop.",
    ],
    "bus": [
        "Allow extra time for boarding, stops and reduced speeds in poor weather.",
        "Keep passengers informed and follow the operator's severe-weather procedure.",
        "Check large-vehicle route restrictions and official road updates before departure.",
        "Carry water and a charged phone, and identify safe stopping points.",
    ],
    "unspecified": [
        "Check the vehicle, tyres, lights and brakes before leaving.",
        "Allow extra time and following distance in rain, fog or strong wind.",
        "Carry water, a charged phone and a plan to stop safely if conditions worsen.",
        "Check official local weather and road updates before departure.",
    ],
}


def vehicle_label(vehicle: str | None) -> str:
    return VEHICLE_LABELS.get((vehicle or "unspecified").lower(), "Vehicle not specified")


def vehicle_note(vehicle: str | None) -> str:
    return VEHICLE_NOTES.get(
        (vehicle or "unspecified").lower(), VEHICLE_NOTES["unspecified"]
    )


def road_precautions(vehicle: str | None) -> List[str]:
    key = (vehicle or "unspecified").lower()
    if key not in ROAD_PRECAUTIONS:
        key = "unspecified"
    return list(ROAD_PRECAUTIONS[key])
