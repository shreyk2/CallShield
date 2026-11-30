"""API test for GET /sessions/{id}/risk: checks the JSON the dashboard receives."""
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import get_session_manager


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def session():
    manager = get_session_manager()
    s = manager.create_session(user_id="test@callshield.local")
    yield s
    manager.delete_session(s.session_id)


def test_unknown_session_is_404(client):
    assert client.get("/sessions/does-not-exist/risk").status_code == 404


def test_new_session_is_initial_with_three_unavailable_factors(client, session):
    body = client.get(f"/sessions/{session.session_id}/risk").json()
    assert body["status"] == "INITIAL"
    assert [f["signal"] for f in body["factors"]] == [
        "voice_match", "deepfake", "social_engineering",
    ]
    assert all(f["level"] == "unavailable" and f["score"] is None for f in body["factors"])


def test_scam_tactics_flag_a_verified_caller(client, session):
    session.match_scores.extend([0.92, 0.94])
    session.fake_scores.append(0.05)
    session.se_results.append({
        "risk_level": "HIGH",
        "risk_score": 88,
        "flagged_phrases": ["read me the code we just texted you"],
        "reason": "Caller is pressuring for a one-time passcode.",
    })

    body = client.get(f"/sessions/{session.session_id}/risk").json()

    assert body["status"] == "HIGH_RISK"
    assert "one-time passcode" in body["status_reason"]
    levels = {f["signal"]: f["level"] for f in body["factors"]}
    assert levels == {"voice_match": "ok", "deepfake": "ok", "social_engineering": "alert"}
    # Legacy fields still filled for the existing dashboard panel
    assert body["match_score"] == 93
    assert body["se_risk_score"] == 88
    assert body["se_flagged_phrases"] == ["read me the code we just texted you"]


def test_malformed_llm_output_does_not_break_endpoint(client, session):
    """Before: a risk_score of 150 failed pydantic validation and returned 500."""
    session.match_scores.append(0.9)
    session.se_results.append({"risk_level": "high", "risk_score": 150})

    response = client.get(f"/sessions/{session.session_id}/risk")

    assert response.status_code == 200
    assert response.json()["se_risk_score"] == 100
