from __future__ import annotations

import copy

import pytest

import assistant


def _post(client, message: str, **overrides):
    payload = {
        "message": message,
        "location_name": "Testville",
        "latitude": 10.0,
        "longitude": 20.0,
    }
    payload.update(overrides)
    return client.post("/api/chat", json=payload)


def _patch_weather(monkeypatch, bundle):
    async def fake_weather(*args, **kwargs):
        return bundle

    monkeypatch.setattr(assistant, "fetch_weather_bundle", fake_weather)


def _patch_llm(monkeypatch, text="Stub narrative grounded in the supplied analysis."):
    async def fake_llm(system_prompt, messages):
        return text

    monkeypatch.setattr(assistant, "call_llm", fake_llm)


# --- Basic endpoint compatibility ------------------------------------------

def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_weather_endpoint_rejects_invalid_coordinates(client):
    response = client.get("/api/weather/current?lat=999&lon=0")
    assert response.status_code == 422


def test_general_weather_keeps_backward_compatible_fields(client, patch_success):
    response = _post(client, "What's the weather like right now?")
    assert response.status_code == 200
    data = response.json()

    # Original contract still present
    assert isinstance(data["response"], str) and data["response"]
    assert data["context"]["location_name"] == "Testville"
    assert data["context"]["model"]

    # New additive fields
    assert data["intent"] == "general_weather"
    assert data["degraded"] is False
    assert data["structured"] is not None
    assert data["structured"]["evidence"]
    assert data["intent_label"] == "General weather"


# --- Agriculture ------------------------------------------------------------

def test_agriculture_assessment_has_evidence_and_risks(client, patch_success):
    response = _post(
        client,
        "Can I grow rice in my area? I have loamy soil and drip irrigation, sowing next week.",
    )
    assert response.status_code == 200
    data = response.json()
    structured = data["structured"]

    assert data["intent"] == "agriculture"
    assert "rice" in structured["assessment"].lower()
    assert "weather alone" in structured["assessment"].lower()

    labels = [item["label"] for item in structured["evidence"]]
    assert "Rainfall" in labels
    assert "Temperature" in labels
    assert "Dry spell" in labels
    assert any(label.startswith("Soil moisture") for label in labels)

    # We do not invent a soil test: the model estimate is clearly labelled.
    soil_detail = next(
        item["detail"] for item in structured["evidence"] if item["label"].startswith("Soil moisture")
    )
    assert "not a soil test" in soil_detail.lower()

    assert structured["risks"]
    assert any(risk["level"] in {"moderate", "high"} for risk in structured["risks"])
    assert "soil_type" not in structured["missing_info"]
    assert "irrigation" not in structured["missing_info"]
    assert "crop_variety" in structured["missing_info"]


def test_agriculture_missing_crop_asks_follow_up(client, patch_success):
    response = _post(client, "Is this week suitable for sowing?")
    data = response.json()
    structured = data["structured"]

    assert data["intent"] == "agriculture"
    assert "crop" in structured["missing_info"]
    assert any("which crop" in question.lower() for question in structured["followups"])
    assert "no crop-specific assessment" in structured["data_scope"].lower()


def test_agriculture_unknown_crop_does_not_invent_requirements(client, patch_success):
    response = _post(client, "Can I grow bananas in my area?")
    data = response.json()
    structured = data["structured"]

    assert data["intent"] == "agriculture"
    assert "bananas" in structured["assessment"].lower()
    assert "crop_profile" in structured["missing_info"]
    assert "documented weather-suitability profile" in structured["assessment"].lower()
    assert not any(item["label"] == "Rainfall" for item in structured["evidence"])


def test_agriculture_handles_missing_soil_moisture(client, monkeypatch, sample_bundle):
    bundle = copy.deepcopy(sample_bundle)
    bundle["current"]["soil_moisture"] = None
    for hour in bundle["hourly"]:
        hour["soil_moisture"] = None
    _patch_weather(monkeypatch, bundle)
    _patch_llm(monkeypatch)

    response = _post(client, "Can I grow rice? I have irrigation, sowing next week.")
    data = response.json()
    soil = next(
        item
        for item in data["structured"]["evidence"]
        if item["label"].startswith("Soil moisture")
    )
    assert soil["value"] == "Unavailable"
    assert "did not provide" in soil["detail"].lower()


# --- Travel -----------------------------------------------------------------

def test_multi_day_travel_assessment(client, patch_success):
    response = _post(client, "Is it safe to travel for the next 3 days?")
    data = response.json()
    structured = data["structured"]

    assert data["intent"] == "travel"
    assert "lowest weather risk" in structured["assessment"].lower()
    assert "cannot guarantee" in structured["assessment"].lower()
    assert "route" in structured["data_scope"].lower()
    assert "not analysed" in structured["data_scope"].lower()

    # current + three daily rows
    assert len(structured["evidence"]) >= 4
    assert any(risk["level"] == "high" for risk in structured["risks"])


def test_travel_without_dates_asks_for_them(client, patch_success):
    response = _post(client, "Which day is best for travel?")
    data = response.json()
    structured = data["structured"]

    assert data["intent"] == "travel"
    assert "travel_dates" in structured["missing_info"]
    assert any("what dates" in question.lower() for question in structured["followups"])


def test_travel_destination_mismatch_is_disclosed(client, patch_success):
    response = _post(client, "Is it safe to travel to New York next week?")
    data = response.json()
    structured = data["structured"]

    assert data["intent"] == "travel"
    assert "new york" in structured["data_scope"].lower()
    assert "testville" in structured["data_scope"].lower()
    assert "destination_location" in structured["missing_info"]


# --- Activities / weather risk ---------------------------------------------

def test_activity_uses_activity_specific_precautions(client, patch_success):
    response = _post(client, "Is it a good day for hiking this weekend?")
    data = response.json()
    structured = data["structured"]

    assert data["intent"] == "activity"
    assert any("start early" in item.lower() for item in structured["precautions"])
    assert structured["thresholds_note"]
    assert "official alerts" in structured["data_scope"].lower()


def test_weather_risk_flags_hazards_and_alert_limitation(client, patch_success):
    response = _post(client, "What are the weather risks this week?")
    data = response.json()
    structured = data["structured"]

    assert data["intent"] == "weather_risk"
    assert structured["risks"]
    assert any(risk["level"] == "high" for risk in structured["risks"])
    assert "no verified official" in structured["official_alerts"].lower()
    assert "not an official" in structured["official_alerts"].lower()
    assert "screening" in structured["thresholds_note"].lower()


def test_official_alerts_question_is_not_fabricated(client, patch_success):
    response = _post(client, "Are there any official weather alerts?")
    data = response.json()
    structured = data["structured"]

    assert data["intent"] == "weather_risk"
    assert any(
        risk["title"] == "Official alerts not available" for risk in structured["risks"]
    )
    assert "cannot verify official alerts" in structured["assessment"].lower()


# --- Follow-up history ------------------------------------------------------

def test_follow_up_keeps_crop_context_from_history(client, patch_success):
    history = [
        {"role": "user", "content": "Can I grow rice in my area?"},
        {"role": "assistant", "content": "Rice needs reliable water and warm temperatures."},
    ]
    response = _post(client, "next week", history=history)
    data = response.json()
    structured = data["structured"]

    assert data["intent"] == "agriculture"
    assert "rice" in structured["assessment"].lower()
    assert data["context"]["intent_inherited"] is True


# --- Graceful failures ------------------------------------------------------

def test_weather_service_failure_degrades_without_inventing_values(
    client, monkeypatch
):
    from fastapi import HTTPException

    async def failing_weather(*args, **kwargs):
        raise HTTPException(status_code=502, detail="Weather service error")

    _patch_llm(monkeypatch)
    monkeypatch.setattr(assistant, "fetch_weather_bundle", failing_weather)

    response = _post(client, "Is it safe to travel for the next 3 days?")
    assert response.status_code == 200
    data = response.json()
    assert data["degraded"] is True
    assert data["structured"]["evidence"] == []
    assert "unavailable" in data["response"].lower()
    assert "no live forecast data" in data["structured"]["data_scope"].lower()


def test_llm_failure_returns_grounded_deterministic_answer(client, monkeypatch, sample_bundle):
    async def fake_weather(*args, **kwargs):
        return sample_bundle

    async def failing_llm(system_prompt, messages):
        raise RuntimeError("LLM unavailable")

    monkeypatch.setattr(assistant, "fetch_weather_bundle", fake_weather)
    monkeypatch.setattr(assistant, "call_llm", failing_llm)

    response = _post(client, "Can I grow rice? I have irrigation, sowing next week.")
    assert response.status_code == 200
    data = response.json()
    assert data["degraded"] is True
    assert "ai narration is temporarily unavailable" in data["response"].lower()
    assert data["structured"]["assessment"]


def test_missing_groq_key_degrades_gracefully(client, monkeypatch, sample_bundle):
    async def fake_weather(*args, **kwargs):
        return sample_bundle

    monkeypatch.setattr(assistant, "fetch_weather_bundle", fake_weather)
    monkeypatch.setattr(assistant, "GROQ_API_KEY", None)

    response = _post(client, "What's the weather like right now?")
    assert response.status_code == 200
    data = response.json()
    assert data["degraded"] is True
    assert "no groq key" in data["response"].lower()


def test_missing_coordinates_returns_graceful_answer(client, patch_success):
    response = _post(
        client, "Can I grow rice?", latitude=0.0, longitude=0.0
    )
    assert response.status_code == 200
    data = response.json()
    assert data["degraded"] is True
    assert data["structured"]["evidence"] == []
    assert "no location coordinates" in data["response"].lower()


# --- Invalid input validation ----------------------------------------------

@pytest.mark.parametrize(
    "payload",
    [
        {"message": ""},
        {"message": "   "},
        {"message": "x" * 2001},
        {"message": "Hello", "latitude": 91.0},
        {"message": "Hello", "longitude": -181.0},
        {"message": "Hello", "sowing_date": "not-a-date"},
        {"message": "Hello", "travel_start": "2026-13-40"},
        {"message": "Hello", "activity_date": "10/12/2026"},
        {"message": "Hello", "history": [{"role": "robot", "content": "hi"}]},
        {"message": "Hello", "history": [{"role": "user", "content": ""}]},
    ],
)
def test_invalid_chat_inputs_return_422(client, payload):
    response = client.post("/api/chat", json=payload)
    assert response.status_code == 422
