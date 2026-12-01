"""VoiceEmbedding + enrollment tests. A fake encoder stands in for SpeechBrain,
so nothing is downloaded and no real model runs."""
import io
import wave

import numpy as np
import pytest
import torch
from fastapi.testclient import TestClient

from app.dependencies import verify_token
from app.main import app
from app.services.voice_embedding import NotEnoughSpeech, VoiceEmbedding

SR = 16000
rng = np.random.default_rng(0)


def tone(seconds, amp=0.3):
    t = np.arange(int(seconds * SR)) / SR
    return amp * np.sin(2 * np.pi * 200 * t)


def room(seconds):
    return 0.001 * rng.standard_normal(int(seconds * SR))


def audio(*parts):
    return torch.from_numpy(np.concatenate(parts).astype(np.float32))


class FakeEncoder:
    """Records what it was given and returns a fixed 192-d embedding."""

    def __init__(self):
        self.inputs = []

    def encode_batch(self, batch):
        self.inputs.append(batch)
        return torch.ones(batch.shape[0], 1, 192)


@pytest.fixture
def embedder(tmp_path):
    e = VoiceEmbedding(embeddings_dir=str(tmp_path))
    e.model = FakeEncoder()  # skips the real lazy load
    return e


def test_only_speech_reaches_the_model(embedder):
    clip = audio(tone(1.5), room(2), tone(1.5), room(2))  # 7 s, about 3 s of it speech
    embedding = embedder.compute_embedding(clip)

    assert embedding.shape == (192,)
    (batch,) = embedder.model.inputs
    assert batch.shape[0] == 1
    seconds_sent = batch.shape[1] / SR
    assert 2.9 <= seconds_sent <= 3.3  # pauses removed, not the full 7 s


def test_mostly_silence_raises_and_never_calls_model(embedder):
    clip = audio(room(5), tone(1.5), room(5))  # 1.5 s of speech: under the 2 s minimum
    with pytest.raises(NotEnoughSpeech):
        embedder.compute_embedding(clip)
    assert embedder.model.inputs == []


def test_verify_speaker_passes_the_error_up(embedder, tmp_path):
    np.save(tmp_path / "caller_embedding.npy", np.ones(192))
    with pytest.raises(NotEnoughSpeech):
        embedder.verify_speaker(audio(room(5)), "caller")


def test_verify_speaker_scores_speech(embedder, tmp_path):
    np.save(tmp_path / "caller_embedding.npy", np.ones(192))
    score = embedder.verify_speaker(audio(tone(3), room(2)), "caller")
    assert score == pytest.approx(1.0)  # fake encoder returns the same vector


# --- Enrollment endpoint ---------------------------------------------------

def wav_upload(samples):
    pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16).tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm)
    return {"audio": ("enroll.wav", buf.getvalue(), "audio/wav")}


@pytest.fixture
def client():
    app.dependency_overrides[verify_token] = lambda: "test@callshield.local"
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_enrollment_with_mostly_silence_is_rejected_as_400(client):
    # 6 s passes the length check, but holds only 1.5 s of speech
    files = wav_upload(np.concatenate([room(3), tone(1.5), room(1.5)]))
    response = client.post("/enrollment/create", files=files, data={"name": "Test"})
    assert response.status_code == 400
    assert "Not enough speech" in response.json()["detail"]


def test_too_short_recording_is_400_not_500(client):
    # Was wrapped into a 500 by the endpoint's catch-all before
    files = wav_upload(tone(2))
    response = client.post("/enrollment/create", files=files, data={"name": "Test"})
    assert response.status_code == 400
    assert "too short" in response.json()["detail"]
