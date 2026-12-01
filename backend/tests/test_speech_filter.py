"""Tests for keep_speech: synthetic audio only, no model or network."""
import numpy as np
import pytest
import torch

from app.services.speech_filter import keep_speech

SR = 16000
rng = np.random.default_rng(0)


def tone(seconds, amp=0.3, freq=200.0):
    """Stand-in for speech: a loud tone (about -13 dBFS at amp 0.3)."""
    t = np.arange(int(seconds * SR)) / SR
    return amp * np.sin(2 * np.pi * freq * t)


def room(seconds, amp=0.001):
    """Stand-in for a pause: faint background noise (about -60 dBFS)."""
    return amp * rng.standard_normal(int(seconds * SR))


def clip(*parts):
    return torch.from_numpy(np.concatenate(parts).astype(np.float32))


def test_drops_pauses_and_keeps_speech():
    audio = clip(tone(1), room(1), tone(1), room(1))
    result = keep_speech(audio, SR)
    # 2 s of speech, plus a few edge frames kept around each word boundary
    assert 1.9 <= result.speech_seconds <= 2.3
    assert result.audio.numel() == round(result.speech_seconds * SR)


def test_pauses_only_returns_nothing():
    result = keep_speech(clip(room(3)), SR)
    assert result.speech_seconds == 0
    assert result.audio.numel() == 0


@pytest.mark.parametrize("audio", [torch.zeros(SR * 2), torch.zeros(0), torch.zeros(100)])
def test_digital_silence_and_tiny_input(audio):
    assert keep_speech(audio, SR).speech_seconds == 0


def test_steady_hum_is_not_speech_when_someone_talks_over_it():
    hum = tone(4, amp=0.01, freq=50)  # about -43 dBFS for the whole clip
    talking = np.concatenate([tone(2), np.zeros(2 * SR)])
    result = keep_speech(clip(hum + talking), SR)
    assert 1.9 <= result.speech_seconds <= 2.2


def test_continuous_talking_is_mostly_kept():
    """No pauses: loudness dips between syllables but it is all speech.

    Slow, deep dips (1 per second, down to -14 dB) so the edge frames can't
    paper over them: without the threshold cap only ~70% would be kept."""
    t = np.arange(4 * SR) / SR
    syllables = 0.6 + 0.4 * np.sin(2 * np.pi * 1 * t)
    audio = clip(tone(4) * syllables)
    assert keep_speech(audio, SR).speech_seconds >= 3.6


def test_quiet_microphone_gives_same_result():
    loud = clip(tone(1), room(1), tone(1), room(1))
    quiet = loud * 0.1  # 20 dB quieter overall
    loud_s = keep_speech(loud, SR).speech_seconds
    quiet_s = keep_speech(quiet, SR).speech_seconds
    assert abs(loud_s - quiet_s) <= 0.03  # within one 30 ms frame


def test_keeps_a_little_either_side_of_each_word():
    audio = clip(room(1), tone(1), room(1))
    # A 1 s word plus edge frames on both sides
    assert keep_speech(audio, SR).speech_seconds > 1.03


def test_accepts_batched_input_and_returns_1d():
    audio = clip(tone(1), room(1)).unsqueeze(0)  # shape (1, samples)
    result = keep_speech(audio, SR)
    assert result.audio.dim() == 1
    assert result.audio.dtype == torch.float32
