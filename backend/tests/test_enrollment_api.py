"""Enrollment endpoint tests. A fake store replaces Supabase and a fake encoder
replaces SpeechBrain, so nothing external runs."""
import io
import wave

import numpy as np
import pytest
import torch
from fastapi.testclient import TestClient

import app.api.enrollment as enrollment
from app.dependencies import AuthUser, get_current_user
from app.main import app
from app.services.voice_embedding import PIPELINE_VERSION
from app.services.voiceprint_store import Voiceprint, VoiceprintStoreError

SR = 16000
rng = np.random.default_rng(0)
ME = AuthUser(id="11111111-aaaa-bbbb-cccc-000000000001", email="me@callshield.test", token="my-jwt")


def tone(seconds, amp=0.3):
    t = np.arange(int(seconds * SR)) / SR
    return amp * np.sin(2 * np.pi * 200 * t)


def room(seconds):
    return 0.001 * rng.standard_normal(int(seconds * SR))


def wav_upload(samples):
    pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm)
    return {"audio": ("enroll.wav", buf.getvalue(), "audio/wav")}


class FakeEncoder:
    def encode_batch(self, batch):
        return torch.ones(batch.shape[0], 1, 192)


class FakeStore:
    """In-memory stand-in for VoiceprintStore. Records which token was used."""

    def __init__(self):
        self.rows = {}
        self.tokens = []
        self.fail = False

    def _check(self, token):
        self.tokens.append(token)
        if self.fail:
            raise VoiceprintStoreError("boom")

    async def save(self, token, user_id, embedding, **meta):
        self._check(token)
        self.rows[user_id] = Voiceprint(embedding=np.asarray(embedding), display_name=meta.get("display_name"),
                                        speech_seconds=meta.get("speech_seconds"),
                                        audio_seconds=meta.get("audio_seconds"),
                                        pipeline_version=meta["pipeline_version"], updated_at="now")

    async def get(self, token, user_id):
        self._check(token)
        return self.rows.get(user_id)

    async def delete(self, token, user_id):
        self._check(token)
        return self.rows.pop(user_id, None) is not None


@pytest.fixture
def store(monkeypatch):
    s = FakeStore()
    monkeypatch.setattr(enrollment, "get_voiceprint_store", lambda: s)
    monkeypatch.setattr(enrollment.voice_embedding, "model", FakeEncoder())
    return s


@pytest.fixture
def client(store):
    app.dependency_overrides[get_current_user] = lambda: ME
    yield TestClient(app)
    app.dependency_overrides.clear()


def enroll(client, samples, name="Me"):
    return client.post("/enrollment/create", files=wav_upload(samples), data={"name": name})


# --- create -------------------------------------------------------------------

def test_create_saves_my_voiceprint_with_my_token(client, store):
    response = enroll(client, np.concatenate([tone(6), room(2)]))
    assert response.status_code == 200
    assert response.json()["user_id"] == ME.email
    vp = store.rows[ME.id]                         # keyed by user id, not email
    assert vp.embedding.shape == (192,)
    assert vp.pipeline_version == PIPELINE_VERSION
    assert vp.display_name == "Me"
    assert 5.5 <= vp.speech_seconds <= 6.5         # pauses not counted
    assert vp.audio_seconds == pytest.approx(8.0, abs=0.05)
    assert store.tokens == [ME.token]              # forwarded so RLS applies


def test_mostly_silence_is_400_and_saves_nothing(client, store):
    response = enroll(client, np.concatenate([room(3), tone(1.5), room(1.5)]))
    assert response.status_code == 400
    assert "Not enough speech" in response.json()["detail"]
    assert store.rows == {}


def test_too_short_recording_is_400(client):
    response = enroll(client, tone(2))
    assert response.status_code == 400
    assert "too short" in response.json()["detail"]


def test_storage_outage_is_503(client, store):
    store.fail = True
    assert enroll(client, tone(6)).status_code == 503


# --- me ------------------------------------------------------------------------

def test_me_before_enrolling(client):
    assert client.get("/enrollment/me").json() == {
        "enrolled": False, "name": None, "speech_seconds": None, "audio_seconds": None,
        "pipeline_version": None, "up_to_date": None, "updated_at": None,
    }


def test_me_after_enrolling(client):
    enroll(client, tone(6))
    body = client.get("/enrollment/me").json()
    assert body["enrolled"] is True
    assert body["up_to_date"] is True


def test_me_flags_a_voiceprint_from_an_older_pipeline(client, store):
    store.rows[ME.id] = Voiceprint(embedding=np.ones(192), display_name="Me", speech_seconds=5,
                                   audio_seconds=6, pipeline_version="ecapa-voxceleb/no-filter")
    assert client.get("/enrollment/me").json()["up_to_date"] is False


# --- delete --------------------------------------------------------------------

def test_delete_my_voiceprint(client, store):
    enroll(client, tone(6))
    assert client.delete("/enrollment/me").status_code == 200
    assert store.rows == {}
    assert client.delete("/enrollment/me").status_code == 404


# --- access control ------------------------------------------------------------

@pytest.mark.parametrize(
    "method, path",
    [("get", "/enrollment/me"), ("delete", "/enrollment/me"), ("post", "/enrollment/create")],
)
def test_every_endpoint_requires_login(store, method, path):
    response = getattr(TestClient(app), method)(path)  # no Authorization header
    assert response.status_code in (401, 422)
    assert store.tokens == []


@pytest.mark.parametrize(
    "method, path",
    [("get", "/enrollment/list"), ("get", "/enrollment/check/someone@x.test"),
     ("delete", "/enrollment/delete/someone@x.test")],
)
def test_old_unprotected_endpoints_are_gone(client, method, path):
    # These let anyone list users or delete another user's voiceprint
    assert getattr(client, method)(path).status_code in (404, 405)
