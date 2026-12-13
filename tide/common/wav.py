"""RIFF WAV reading (any common PCM/float format and rate) and shipping PCM16 writing."""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

from tide.common.constants import CHANNELS, SAMPLE_RATE
from tide.common.errors import TideError

_FMT_PCM, _FMT_FLOAT, _FMT_EXTENSIBLE = 1, 3, 0xFFFE


def _bad(path: Path, message: str, hint: str = "Provide a RIFF/WAVE PCM or float file.") -> TideError:
    return TideError("INVALID_INPUT", str(path), message, hint)


def _chunks(path: Path, data: bytes):
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise _bad(path, "not a RIFF/WAVE file")
    pos = 12
    while pos + 8 <= len(data):
        cid = data[pos:pos + 4]
        size = struct.unpack_from("<I", data, pos + 4)[0]
        yield cid, data[pos + 8:pos + 8 + size]
        pos += 8 + size + (size & 1)


def read_wav(path: Path) -> tuple[int, np.ndarray]:
    """Return (sample_rate, float32 array frames x channels in [-1, 1))."""
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise TideError("IO_ERROR", str(path), f"cannot read file: {exc.strerror}", "Check the path.") from exc
    fmt = body = None
    for cid, chunk in _chunks(path, data):
        if cid == b"fmt ":
            fmt = chunk
        elif cid == b"data":
            body = chunk
    if fmt is None or body is None or len(fmt) < 16:
        raise _bad(path, "missing fmt or data chunk")
    tag, channels, rate, _, _, bits = struct.unpack_from("<HHIIHH", fmt)
    if tag == _FMT_EXTENSIBLE and len(fmt) >= 26:
        tag = struct.unpack_from("<H", fmt, 24)[0]
    if channels < 1 or rate < 1:
        raise _bad(path, "invalid channel count or sample rate")
    width = bits // 8
    usable = len(body) - len(body) % (width * channels) if width else 0
    raw = body[:usable]
    if tag == _FMT_PCM and bits == 8:
        samples = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128.0) / 128.0
    elif tag == _FMT_PCM and bits == 16:
        samples = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    elif tag == _FMT_PCM and bits == 24:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        samples = (np.where(v >= 1 << 23, v - (1 << 24), v)).astype(np.float32) / float(1 << 23)
    elif tag == _FMT_PCM and bits == 32:
        samples = (np.frombuffer(raw, "<i4").astype(np.float64) / 2147483648.0).astype(np.float32)
    elif tag == _FMT_FLOAT and bits in (32, 64):
        samples = np.frombuffer(raw, "<f4" if bits == 32 else "<f8").astype(np.float32)
    else:
        raise _bad(path, f"unsupported WAV format tag={tag} bits={bits}", "Use PCM 8/16/24/32-bit or float 32/64.")
    return rate, samples.reshape(-1, channels)


def pcm16_bytes(audio: np.ndarray) -> bytes:
    """Interleaved little-endian PCM16, round-to-nearest-even of x * 32768, bounded."""
    pcm = np.clip(np.rint(np.asarray(audio, dtype=np.float64) * 32768.0), -32768, 32767)
    return pcm.astype("<i2").tobytes()


def write_wav(path: Path, audio: np.ndarray) -> None:
    """Write the shipping format: 48 kHz stereo PCM16 WAV with a canonical 44-byte header."""
    path = Path(path)
    arr = np.asarray(audio)
    if arr.ndim != 2 or arr.shape[1] != CHANNELS:
        raise TideError("INVALID_INPUT", str(path), f"audio shape {arr.shape} is not (frames, {CHANNELS})",
                        "Pass a stereo float array.")
    if not np.isfinite(arr).all():
        raise TideError("INVALID_INPUT", str(path), "audio contains NaN or infinity", "Fix the producing stage.")
    body = pcm16_bytes(arr)
    header = (b"RIFF" + struct.pack("<I", 36 + len(body)) + b"WAVEfmt " +
              struct.pack("<IHHIIHH", 16, _FMT_PCM, CHANNELS, SAMPLE_RATE, SAMPLE_RATE * CHANNELS * 2, CHANNELS * 2, 16) +
              b"data" + struct.pack("<I", len(body)))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + body)
