"""Independent test WAV writer (does not use the code under test): PCM 16/24/32 and float32 at any rate."""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np


def tone(
    rate: int, seconds: float, hz: float, channels: int = 1, amp: float = 0.5
) -> np.ndarray:
    t = np.arange(round(rate * seconds)) / rate
    return np.repeat((amp * np.sin(2 * np.pi * hz * t))[:, None], channels, axis=1)


def noise(
    rate: int, seconds: float, seed: int = 1, channels: int = 1, amp: float = 0.3
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return amp * rng.uniform(-1, 1, (round(rate * seconds), channels))


def write_pcm_wav(
    path: Path, rate: int, audio: np.ndarray, bits: int = 16, floating: bool = False
) -> Path:
    channels = audio.shape[1]
    if floating:
        raw, tag, bits = audio.astype("<f4").tobytes(), 3, 32
    elif bits == 16:
        raw, tag = np.round(audio * 32767).astype("<i2").tobytes(), 1
    elif bits == 24:
        ints = np.round(audio * 8388607).astype("<i4").reshape(-1)
        raw, tag = b"".join(struct.pack("<i", int(v))[:3] for v in ints), 1
    else:
        raw, tag = np.round(audio * 2147483647).astype("<i4").tobytes(), 1
    block = channels * bits // 8
    fmt = struct.pack("<HHIIHH", tag, channels, rate, rate * block, block, bits)
    body = (
        b"WAVE"
        + b"fmt "
        + struct.pack("<I", 16)
        + fmt
        + b"data"
        + struct.pack("<I", len(raw))
        + raw
    )
    path.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)
    return path
