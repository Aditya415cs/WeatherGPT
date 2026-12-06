from datetime import date

from crops import find_crops, get_crop
from intents import (
    classify_intent,
    detect_activity,
    detect_destination,
    extract_slots,
    find_date_range,
)


# --- Intent classification -------------------------------------------------

def test_general_weather_intent():
    result = classify_intent("Will it rain tomorrow?")
    assert result.intent == "general_weather"
    assert result.confidence > 0


def test_agriculture_intent():
    assert classify_intent("Can I grow rice in my area?").intent == "agriculture"
    assert classify_intent("Is this week suitable for sowing?").intent == "agriculture"
    assert classify_intent("Will rainfall be sufficient for my crop?").intent == "agriculture"


def test_travel_intent():
    assert classify_intent("Is it safe to travel for the next 2-3 days?").intent == "travel"
    assert classify_intent("Which day is best for travel?").intent == "travel"
    assert classify_intent("Should I postpone my trip?").intent == "travel"


def test_activity_intent():
    assert classify_intent("Is it a good day for a picnic?").intent == "activity"
    assert classify_intent("Can I go hiking this weekend?").intent == "activity"
    assert classify_intent("Is it okay to do construction tomorrow?").intent == "activity"


def test_weather_risk_intent():
    assert classify_intent("What are the weather risks this weekend?").intent == "weather_risk"
    assert classify_intent("Are there any official weather alerts?").intent == "weather_risk"
    assert classify_intent("Any heat or wind hazards coming?").intent == "weather_risk"


def test_ambiguous_message_falls_back_safely():
    result = classify_intent("Hello there, can you help me?")
    assert result.intent == "general_weather"
    assert result.confidence <= 0.5


def test_follow_up_inherits_intent():
    result = classify_intent("next week", ["Can I grow rice in my area?"])
    assert result.intent == "agriculture"
    assert result.inherited is True

    result = classify_intent("next week", ["Is it safe to travel?"])
    assert result.intent == "travel"

    # An explicit new general-weather question should not inherit.
    result = classify_intent("what's the weather tomorrow?", ["Can I grow rice?"])
    assert result.intent == "general_weather"


# --- Date parsing -----------------------------------------------------------

def test_relative_date_ranges():
    today = date(2026, 12, 9)  # Wednesday

    r = find_date_range("next 2-3 days", today=today)
    assert r is not None
    assert r.start == today
    assert r.days == 3

    r = find_date_range("in 2-3 days", today=today)
    assert r is not None
    assert r.start == today.replace(day=11)
    assert r.end == today.replace(day=12)

    r = find_date_range("this weekend", today=today)
    assert r is not None
    assert r.start == date(2026, 12, 12)
    assert r.end == date(2026, 12, 13)

    r = find_date_range("next weekend", today=today)
    assert r is not None
    assert r.start == date(2026, 12, 19)
    assert r.end == date(2026, 12, 20)

    r = find_date_range("next week", today=today)
    assert r is not None
    assert r.start == date(2026, 12, 14)
    assert r.end == date(2026, 12, 20)

    r = find_date_range("this week", today=today)
    assert r is not None
    assert r.start == today
    assert r.days == 7


def test_named_dates_and_iso_dates():
    today = date(2026, 12, 9)

    r = find_date_range("10-12 December", today=today)
    assert r is not None
    assert r.start == date(2026, 12, 10)
    assert r.end == date(2026, 12, 12)

    r = find_date_range("Dec 10 to Dec 12", today=today)
    assert r is not None
    assert r.start == date(2026, 12, 10)
    assert r.end == date(2026, 12, 12)

    r = find_date_range("2026-12-10", today=today)
    assert r is not None
    assert r.start == date(2026, 12, 10)

    assert find_date_range("sometime eventually", today=today) is None


# --- Slot extraction --------------------------------------------------------

def test_slots_from_natural_language():
    today = date(2026, 12, 9)
    slots = extract_slots(
        "Can I grow rice? I have loamy soil and drip irrigation, sowing next week.",
        today=today,
    )
    assert slots.crops == ["rice"]
    assert slots.soil_type == "Loam"
    assert slots.irrigation == "drip irrigation"
    assert slots.date_range is not None
    assert slots.date_range.start == date(2026, 12, 14)


def test_unknown_crop_is_captured():
    slots = extract_slots("Can I grow bananas in my area?")
    assert slots.crops == []
    assert slots.unknown_crop == "bananas"


def test_activity_detection():
    assert detect_activity("Can we go kayaking?") == ("boating", "boating")
    assert detect_activity("I'm planning a wedding") == ("event", "outdoor event")
    assert detect_activity("Is it good for a hike?") == ("hiking", "hiking")


def test_destination_detection():
    assert detect_destination("Is it safe to travel to New York next week?") == "New York"
    assert detect_destination("Can I grow rice in my area?") is None
    assert (
        detect_destination(
            "Is it safe to travel to San Francisco?",
            selected_name="San Francisco, California, United States",
        )
        is None
    )


def test_crop_lookup_and_aliases():
    assert get_crop("rice") is not None
    assert get_crop("tomato") is not None
    assert [crop.key for crop in find_crops("I grow corn and wheat")] == ["wheat", "maize"]
    assert find_crops("I grow bananas") == []
