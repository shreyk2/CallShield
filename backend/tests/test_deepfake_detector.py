"""DeepfakeDetector must report 'unknown' (None), never a fake 0.0, when it can't run."""
import pytest

from app.services.deepfake_detector import DeepfakeDetector

WAV = DeepfakeDetector("http://unused", "").bytes_to_wav(b"\x00\x00" * 1600)


@pytest.mark.asyncio
async def test_missing_api_key_returns_none():
    detector = DeepfakeDetector(api_url="https://aurigin.ai/api-ext", api_key="")
    assert await detector.detect(WAV) is None


@pytest.mark.asyncio
async def test_unreachable_api_returns_none():
    # Port 9 on localhost has nothing listening: connection refused, no internet needed
    detector = DeepfakeDetector(api_url="http://127.0.0.1:9", api_key="test-key")
    assert await detector.detect(WAV) is None
