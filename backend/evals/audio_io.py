"""Load eval clips as 16 kHz mono float tensors.

WAV files that are already 16 kHz mono 16-bit are read directly, including
the WAVE_FORMAT_EXTENSIBLE header that macOS afconvert writes (Python's
`wave` module rejects it). Anything else (.m4a from Voice Memos, other rates)
is converted first with macOS's built-in `afconvert`.
"""
import struct
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import torch

SAMPLE_RATE = 16000
_PCM = 1
_EXTENSIBLE = 0xFFFE


class UnsupportedWav(ValueError):
    pass


def parse_wav(data: bytes) -> np.ndarray:
    """Return int16 samples from a 16 kHz mono 16-bit PCM WAV (plain or extensible)."""
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise UnsupportedWav("not a RIFF/WAVE file")
    fmt = samples = None
    pos = 12
    while pos + 8 <= len(data):
        chunk_id = data[pos:pos + 4]
        size = struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        if chunk_id == b"fmt ":
            fmt = struct.unpack("<HHIIHH", body[:16])
        elif chunk_id == b"data":
            samples = body
        pos += 8 + size + (size & 1)  # chunks are word-aligned
    if fmt is None or samples is None:
        raise UnsupportedWav("missing fmt or data chunk")
    tag, channels, rate, _, _, bits = fmt
    if tag not in (_PCM, _EXTENSIBLE) or (channels, rate, bits) != (1, SAMPLE_RATE, 16):
        raise UnsupportedWav(f"need 16 kHz mono 16-bit PCM, got tag={tag} ch={channels} rate={rate} bits={bits}")
    return np.frombuffer(samples[: len(samples) // 2 * 2], dtype=np.int16)


def load_clip(path: str | Path) -> torch.Tensor:
    """Load any clip as a 1-D float tensor in [-1, 1] at 16 kHz mono."""
    path = Path(path)
    if path.suffix.lower() == ".wav":
        try:
            pcm = parse_wav(path.read_bytes())
            return torch.from_numpy(pcm.astype(np.float32) / 32768.0)
        except UnsupportedWav:
            pass  # wrong rate/channels: convert below
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "clip.wav"
        subprocess.run(
            ["afconvert", "-f", "WAVE", "-d", f"LEI16@{SAMPLE_RATE}", "-c", "1", str(path), str(out)],
            check=True, capture_output=True,
        )
        pcm = parse_wav(out.read_bytes())
    return torch.from_numpy(pcm.astype(np.float32) / 32768.0)
