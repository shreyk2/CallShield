"""DeepfakeDetector tests. All HTTP is faked with httpx.MockTransport: no real
Aurigin calls, so no API credits are used."""
import httpx
import pytest

from app.services.deepfake_detector import DeepfakeDetector

WAV = DeepfakeDetector("http://unused", "").bytes_to_wav(b"\x00\x00" * 1600)
API = "https://api.aurigin.ai/v1"

# Shape copied from Aurigin's v1 OpenAPI example (PredictResponse)
V1_RESPONSE = {
    "prediction_id": "pred_123",
    "global": {"score": 0.87, "confidence": 0.74, "result": "spoofed", "reason": None},
    "segments": [
        {"start": 0.0, "end": 5.0, "scores": [0.87], "confidence": 0.74, "result": "spoofed"}
    ],
    "model": "apollo-5-1-2026-07-20",
    "processing_time": 0.42,
    "audio_duration": 5.0,
    "warnings": [],
}


def detector_returning(status, body, seen=None):
    """Detector whose HTTP calls get a canned response; records each request in `seen`."""
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=body)
    return DeepfakeDetector(API, "test-key", transport=httpx.MockTransport(handler))


# --- Happy path -------------------------------------------------------------

@pytest.mark.asyncio
async def test_reads_global_score_from_v1_response():
    assert await detector_returning(200, V1_RESPONSE).detect(WAV) == 0.87


@pytest.mark.asyncio
async def test_sends_audio_to_v1_predict_with_api_key():
    seen = []
    await detector_returning(200, V1_RESPONSE, seen).detect(WAV)

    request = seen[0]
    assert str(request.url) == "https://api.aurigin.ai/v1/predict"
    assert request.method == "POST"
    assert request.headers["x-api-key"] == "test-key"
    body = request.read()
    assert b'name="file"; filename="recording.wav"' in body
    assert b"RIFF" in body  # the WAV bytes themselves were uploaded


@pytest.mark.asyncio
async def test_real_voice_score_of_zero_is_a_result_not_a_failure():
    response = {**V1_RESPONSE, "global": {"score": 0.0, "result": "bonafide"}}
    assert await detector_returning(200, response).detect(WAV) == 0.0


# --- Anything unexpected means "unknown" (None), never 0.0 -------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 413, 422, 500, 503])
async def test_http_errors_return_none(status):
    body = {"error": "x", "message": "y", "correlation_id": "z"}
    assert await detector_returning(status, body).detect(WAV) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {"predictions": ["fake"], "global_probability": [0.9]},   # old v0 format
        {"global": {}},                                            # no score
        {"global": {"score": "0.9"}},                              # wrong type
        {"global": {"score": 1.5}},                                # out of range
        {"global": {"score": True}},                               # bool is not a score
        {"global": None},
    ],
)
async def test_unusable_responses_return_none(body):
    assert await detector_returning(200, body).detect(WAV) is None


@pytest.mark.asyncio
async def test_missing_api_key_returns_none_without_calling_api():
    seen = []
    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=V1_RESPONSE)
    detector = DeepfakeDetector(API, "", transport=httpx.MockTransport(handler))
    assert await detector.detect(WAV) is None
    assert seen == []


@pytest.mark.asyncio
async def test_unreachable_api_returns_none():
    def handler(request):
        raise httpx.ConnectError("connection refused")
    detector = DeepfakeDetector(API, "test-key", transport=httpx.MockTransport(handler))
    assert await detector.detect(WAV) is None
