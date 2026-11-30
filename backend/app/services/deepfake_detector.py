"""Deepfake Detector - API wrapper for AI voice clone detection using Aurigin.AI"""
import io
import time
import wave
from typing import Optional

import httpx


class DeepfakeDetector:
    """Detect AI-generated/synthetic speech using Aurigin.AI"""
    
    def __init__(
        self,
        api_url: str,
        api_key: str,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ):
        """
        Initialize deepfake detector.

        Args:
            api_url: Base URL for Aurigin.AI API (v1: https://api.aurigin.ai/v1)
            api_key: API key for authentication (x-api-key header)
            transport: Optional httpx transport. Tests pass a fake one so no
                real request (and no API credit) is ever used.
        """
        self.api_url = api_url.rstrip('/')
        self.api_key = api_key
        self.use_stub = not api_key
        self.transport = transport

    async def detect(self, audio_bytes: bytes) -> Optional[float]:
        """
        Detect if audio is AI-generated using Aurigin.AI API (v1).
        Uploads the WAV as multipart/form-data in the "file" field.

        v1 response (relevant part):
            {"global": {"score": 0.0-1.0, "result": "bonafide" | "spoofed" | ...}, ...}
        where score 0 = real voice and 1 = AI-generated.

        Args:
            audio_bytes: WAV format audio bytes (Aurigin's limit is 5 MB)

        Returns:
            Probability [0, 1] that audio is synthetic, or None if the check
            could not run (no API key, API error, bad response). None must not
            be treated as 0.0: "we don't know" is not the same as "looks real".
        """
        if self.use_stub:
            return None  # No API key configured

        try:
            start = time.time()
            async with httpx.AsyncClient(timeout=30.0, transport=self.transport) as client:
                response = await client.post(
                    f"{self.api_url}/predict",
                    headers={"x-api-key": self.api_key},
                    data={"device": "api"},
                    files={"file": ("recording.wav", audio_bytes, "audio/wav")},
                )

            if response.status_code != 200:
                # e.g. 401 bad key, 413 file over 5 MB, 422 unreadable audio
                print(f"✗ Aurigin.AI HTTP {response.status_code}: {response.text[:200]}")
                return None

            result = response.json()
            score = (result.get("global") or {}).get("score")
            # bool is a subclass of int in Python, so reject it explicitly
            if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0.0 <= score <= 1.0:
                print(f"✗ Aurigin.AI response missing a valid global.score: {str(result)[:200]}")
                return None

            label = result["global"].get("result", "?")
            print(f"  ✓ Aurigin.AI: {score:.3f} ({label}) in {time.time() - start:.1f}s")
            return float(score)

        except Exception as e:
            print(f"✗ Aurigin.AI detection error: {e}")
            return None
    
    def bytes_to_wav(self, pcm_bytes: bytes, sample_rate: int = 16000) -> bytes:
        """
        Convert PCM bytes to WAV format for API submission.
        
        Args:
            pcm_bytes: Raw PCM audio bytes (16-bit)
            sample_rate: Sample rate in Hz
            
        Returns:
            WAV format audio bytes
        """
        buffer = io.BytesIO()
        with wave.open(buffer, 'wb') as wav_file:
            wav_file.setnchannels(1)  # Mono
            wav_file.setsampwidth(2)  # 16-bit
            wav_file.setframerate(sample_rate)
            wav_file.writeframes(pcm_bytes)
        return buffer.getvalue()
