"""POST /sessions: the caller's voiceprint is loaded once when the call starts."""
import numpy as np
import pytest
from fastapi.testclient import TestClient

import app.api.sessions as sessions
from app.dependencies import AuthUser, get_current_user
from app.main import app
from app.services import get_session_manager
from app.services.voiceprint_store import Voiceprint, VoiceprintStoreError

ME = AuthUser(id="11111111-aaaa-bbbb-cccc-000000000001", email="me@callshield.test", token="my-jwt")
VP = Voiceprint(embedding=np.full(192, 0.5, dtype=np.float32), display_name="Me",
                speech_seconds=12, audio_seconds=15, pipeline_version="v1")


class FakeStore:
    def __init__(self, result=None, fail=False):
        self.result, self.fail, self.calls = result, fail, []

    async def get(self, token, user_id):
        self.calls.append((token, user_id))
        if self.fail:
            raise VoiceprintStoreError("down")
        return self.result


@pytest.fixture
def client():
    app.dependency_overrides[get_current_user] = lambda: ME
    yield TestClient(app)
    app.dependency_overrides.clear()


def use_store(monkeypatch, store):
    monkeypatch.setattr(sessions, "get_voiceprint_store", lambda: store)
    return store


def test_session_carries_my_voiceprint(client, monkeypatch):
    store = use_store(monkeypatch, FakeStore(result=VP))
    response = client.post("/sessions")
    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == ME.email                 # display identity unchanged
    assert store.calls == [(ME.token, ME.id)]          # my token, my id
    session = get_session_manager().get_session(body["session_id"])
    assert np.array_equal(session.voiceprint, VP.embedding)
    get_session_manager().delete_session(body["session_id"])


def test_no_voiceprint_means_no_call(client, monkeypatch):
    use_store(monkeypatch, FakeStore(result=None))
    response = client.post("/sessions")
    assert response.status_code == 409
    assert "Enroll your voice first" in response.json()["detail"]


def test_storage_outage_is_503(client, monkeypatch):
    use_store(monkeypatch, FakeStore(fail=True))
    assert client.post("/sessions").status_code == 503


def test_starting_a_call_requires_login(monkeypatch):
    store = use_store(monkeypatch, FakeStore(result=VP))
    assert TestClient(app).post("/sessions").status_code in (401, 422)
    assert store.calls == []
