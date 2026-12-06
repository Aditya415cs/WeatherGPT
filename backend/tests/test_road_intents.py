from __future__ import annotations

from datetime import date, timedelta

from intents import (
    classify_intent,
    detect_departure,
    detect_road_places,
    detect_road_vehicle,
    extract_slots,
    find_comparison_dates,
    find_date_mentions,
)
from schemas import ChatMessage


TODAY = date.today()
TOMORROW = TODAY + timedelta(days=1)
DAY_AFTER = TODAY + timedelta(days=2)


def test_road_question_is_classified_as_travel():
    result = classify_intent("Is it safe to drive from Bengaluru to Mysuru tomorrow?")
    assert result.intent == "travel"


def test_road_slots_extract_places_vehicle_and_departure():
    slots = extract_slots(
        "Is it safe to drive from Bengaluru to Mysuru tomorrow at 6:30 am by car?"
    )

    assert slots.origin == "Bengaluru"
    assert slots.destination == "Mysuru"
    assert slots.vehicle == "car"
    assert slots.road_requested is True
    assert slots.departure_time == "06:30"
    assert slots.departure_explicit is True


def test_road_vehicle_aliases_and_no_inference_from_drive():
    assert detect_road_vehicle("by motorcycle") == "motorcycle"
    assert detect_road_vehicle("take a coach") == "bus"
    assert detect_road_vehicle("in my car") == "car"
    assert detect_road_vehicle("I will drive") is None


def test_road_places_support_lowercase_and_origin_only():
    assert detect_road_places("bengaluru to mysuru tomorrow") == (
        "bengaluru",
        "mysuru",
    )
    assert detect_road_places("from bengaluru tomorrow") == ("bengaluru", None)
    assert detect_road_places("drive to mysuru tomorrow") == (None, "mysuru")


def test_non_road_travel_to_destination_is_not_road_requested():
    slots = extract_slots("Is it safe to travel to New York next week?")
    assert slots.destination == "New York"
    assert slots.road_requested is False


def test_flight_and_train_are_not_road_travel():
    flight = extract_slots("Is my flight from Bengaluru to Mysuru safe tomorrow?")
    train = extract_slots("Is my train from Bengaluru to Mysuru safe tomorrow?")

    assert flight.road_requested is False
    assert flight.travel_mode == "flight"
    assert train.road_requested is False
    assert train.travel_mode == "train"


def test_compare_dates_are_individual_days_not_a_range():
    mentions = find_date_mentions("compare tomorrow with the day after", today=TODAY)
    assert mentions == [TOMORROW, DAY_AFTER]

    comparisons = find_comparison_dates(
        "compare tomorrow with the day after", today=TODAY
    )
    assert [item.start for item in comparisons] == [TOMORROW, DAY_AFTER]


def test_comparison_slots_inherit_but_new_explicit_date_wins():
    history = [
        ChatMessage(
            role="user",
            content="Compare tomorrow with the day after from Bengaluru to Mysuru",
        ),
        ChatMessage(role="assistant", content="Compared."),
    ]

    follow_up = extract_slots("What about tomorrow?", history=history, today=TODAY)
    assert follow_up.date_range is not None
    assert follow_up.date_range.start == TOMORROW
    assert follow_up.travel_dates == []


def test_compare_departure_words_do_not_create_silent_time():
    slots = extract_slots(
        "What is the best time to leave from Bengaluru to Mysuru tomorrow?"
    )
    assert slots.compare_departures is True
    assert slots.departure_time is None
    assert slots.departure_explicit is False


def test_departure_parsing_marks_assumptions():
    value, explicit, note = detect_departure("leave at 6 pm")
    assert value == "18:00"
    assert explicit is True
    assert note == ""

    value, explicit, note = detect_departure("leave in the morning")
    assert value == "08:00"
    assert explicit is False
    assert "clearly labelled planning estimate" in note

    assert detect_departure("tomorrow") == (None, False, "")


def test_date_comparison_parser_ignores_non_comparison_range():
    assert find_comparison_dates("from Dec 10 to Dec 12", today=TODAY) == []
