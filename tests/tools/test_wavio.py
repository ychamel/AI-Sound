"""wavio reads exact PCM16 and rejects other formats with a path."""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np
import pytest

from tide.common import TideError, write_wav
from tide.review.wavio import read_pcm16


def test_roundtrip_is_exact_int16(tmp_path: Path) -> None:
    audio = np.linspace(-0.5, 0.5, 2000, dtype=np.float32).reshape(1000, 2)
    write_wav(tmp_path / "a.wav", audio)
    pcm = read_pcm16(tmp_path / "a.wav")
    assert (
        pcm.header.sample_rate,
        pcm.header.channels,
        pcm.header.bits,
        pcm.header.frames,
    ) == (48000, 2, 16, 1000)
    assert pcm.samples.dtype == np.int16 and pcm.samples.shape == (1000, 2)
    assert pcm.samples[0, 0] == -16384


def test_rejects_float_wav_and_garbage(tmp_path: Path) -> None:
    body = struct.pack("<HHIIHH", 3, 2, 48000, 48000 * 8, 8, 32) + b""
    data = np.zeros(4, dtype="<f4").tobytes()
    blob = (
        b"RIFF"
        + struct.pack("<I", 36 + len(data))
        + b"WAVEfmt "
        + struct.pack("<I", 16)
        + body
        + b"data"
        + struct.pack("<I", len(data))
        + data
    )
    (tmp_path / "f.wav").write_bytes(blob)
    with pytest.raises(TideError) as err:
        read_pcm16(tmp_path / "f.wav")
    assert (
        err.value.code == "INVALID_INPUT" and str(tmp_path / "f.wav") == err.value.path
    )
    (tmp_path / "x.wav").write_bytes(b"nope")
    with pytest.raises(TideError):
        read_pcm16(tmp_path / "x.wav")
