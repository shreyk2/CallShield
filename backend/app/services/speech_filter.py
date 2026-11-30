"""Keep only the speech in an audio clip before computing a voiceprint.

Voice embeddings are thrown off by silence, breathing and room noise, so both
enrollment and live verification drop those parts first.

This is a simple loudness-based voice activity detector (no extra model):
1. Split the audio into 30 ms frames and measure each frame's loudness in dB.
2. Estimate the clip's noise floor (its quietest frames) and its speech level
   (its loudest frames).
3. Keep frames that are clearly louder than the noise floor, plus a couple of
   frames either side so the edges of words are not clipped.

The threshold adapts to each clip, so a quiet microphone and a loud one give
the same result. Known limit: a clip that is nothing but a steady hum louder
than ABSOLUTE_FLOOR_DB is indistinguishable from steady speech by loudness
alone. In practice the live window always contains some actual speech.
"""
from dataclasses import dataclass

import numpy as np
import torch

FRAME_MS = 30
ABSOLUTE_FLOOR_DB = -50.0  # anything quieter is always silence
ABOVE_NOISE_DB = 10.0      # speech is at least this much louder than the noise floor...
BELOW_PEAK_DB = 20.0       # ...but a frame within this much of the speech level always counts
NOISE_PERCENTILE = 10      # the quietest 10% of frames approximate the noise floor
PEAK_PERCENTILE = 95       # the loudest 5% approximate the speech level
EDGE_FRAMES = 2            # frames kept either side of speech (soft starts/ends of words)


@dataclass
class SpeechResult:
    audio: torch.Tensor     # only the speech frames, joined, 1-D float
    speech_seconds: float   # how much speech was kept


def keep_speech(audio: torch.Tensor, sample_rate: int = 16000) -> SpeechResult:
    """Return only the frames of `audio` that contain speech."""
    samples = audio.detach().cpu().numpy().astype(np.float32).reshape(-1)
    frame_len = int(sample_rate * FRAME_MS / 1000)
    n_frames = len(samples) // frame_len
    if n_frames == 0:
        return SpeechResult(torch.zeros(0), 0.0)

    frames = samples[: n_frames * frame_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    loudness_db = 20 * np.log10(rms + 1e-10)

    noise_floor = np.percentile(loudness_db, NOISE_PERCENTILE)
    speech_level = np.percentile(loudness_db, PEAK_PERCENTILE)
    # The cap (speech_level - BELOW_PEAK_DB) matters when the clip has no
    # pauses: then the "noise floor" is really speech, and noise_floor + 10 dB
    # would throw most of it away.
    threshold = max(
        ABSOLUTE_FLOOR_DB,
        min(noise_floor + ABOVE_NOISE_DB, speech_level - BELOW_PEAK_DB),
    )
    is_speech = loudness_db > threshold

    if EDGE_FRAMES and is_speech.any():
        # Widen each run of speech by EDGE_FRAMES on both sides
        window = np.ones(2 * EDGE_FRAMES + 1)
        is_speech = np.convolve(is_speech.astype(float), window, mode="same") > 0

    kept = frames[is_speech].reshape(-1)
    return SpeechResult(torch.from_numpy(kept.copy()), kept.size / sample_rate)
