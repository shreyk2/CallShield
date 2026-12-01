"""Tests for evals.audio_io.parse_wav with hand-built WAV bytes."""
import struct

import numpy as np
import pytest

from evals.audio_io import UnsupportedWav, parse_wav

SAMPLES = np.array([0, 1000, -1000, 32767, -32768], dtype=np.int16)


def wav_bytes(tag=1, channels=1, rate=16000, bits=16, extra_chunk=False):
    block = channels * bits // 8
    fmt_body = struct.pack("<HHIIHH", tag, channels, rate, rate * block, block, bits)
    if tag == 0xFFFE:
        # cbSize, valid bits, channel mask, then the 16-byte PCM subformat GUID
        fmt_body += struct.pack("<HHI", 22, bits, 4) + b"\x01\x00\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"
    chunks = b"fmt " + struct.pack("<I", len(fmt_body)) + fmt_body
    if extra_chunk:
        chunks += b"LIST" + struct.pack("<I", 3) + b"abc\x00"  # odd size: padded
    data = SAMPLES.tobytes()
    chunks += b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WAVE" + chunks


def test_plain_pcm():
    assert np.array_equal(parse_wav(wav_bytes()), SAMPLES)


def test_extensible_header_from_afconvert():
    # Python's wave module raises "unknown format: 65534" on this
    assert np.array_equal(parse_wav(wav_bytes(tag=0xFFFE)), SAMPLES)


def test_skips_unknown_chunks_with_padding():
    assert np.array_equal(parse_wav(wav_bytes(extra_chunk=True)), SAMPLES)


@pytest.mark.parametrize(
    "kwargs",
    [{"rate": 44100}, {"channels": 2}, {"bits": 24}, {"tag": 3}],  # 3 = float
)
def test_rejects_other_formats(kwargs):
    with pytest.raises(UnsupportedWav):
        parse_wav(wav_bytes(**kwargs))


def test_rejects_non_wav():
    with pytest.raises(UnsupportedWav):
        parse_wav(b"not audio at all")
