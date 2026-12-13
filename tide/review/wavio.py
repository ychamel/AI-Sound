"""Exact integer WAV reading for review checks (header fields plus raw int16 frames)."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from tide.common import TideError

_FMT_PCM = 1


@dataclass(frozen=True)
class WavHeader:
    """Fields of the RIFF `fmt ` and `data` chunks of one WAV file."""

    sample_rate: int
    channels: int
    bits: int
    format_tag: int
    frames: int


@dataclass(frozen=True)
class Pcm16:
    """Decoded shipping WAV: header plus `(frames, channels)` int16 samples."""

    header: WavHeader
    samples: np.ndarray


def _invalid(path: Path, message: str) -> TideError:
    return TideError(
        "INVALID_INPUT", str(path), message, "Provide a RIFF/WAVE PCM16 file."
    )


def read_header_and_data(path: Path) -> tuple[WavHeader, bytes]:
    """Parse RIFF chunks; the data length must be a whole number of frames."""
    path = Path(path)
    try:
        blob = path.read_bytes()
    except OSError as exc:
        raise TideError(
            "IO_ERROR",
            str(path),
            f"cannot read file: {exc.strerror}",
            "Check the path.",
        ) from exc
    if len(blob) < 12 or blob[:4] != b"RIFF" or blob[8:12] != b"WAVE":
        raise _invalid(path, "not a RIFF/WAVE file")
    fmt: tuple[int, int, int, int] | None = None
    data: bytes | None = None
    pos = 12
    while pos + 8 <= len(blob):
        chunk_id = blob[pos : pos + 4]
        size = struct.unpack_from("<I", blob, pos + 4)[0]
        body = blob[pos + 8 : pos + 8 + size]
        if chunk_id == b"fmt " and len(body) >= 16:
            tag, channels, rate, _, _, bits = struct.unpack_from("<HHIIHH", body)
            fmt = (tag, channels, rate, bits)
        elif chunk_id == b"data":
            data = body
        pos += 8 + size + (size & 1)
    if fmt is None or data is None:
        raise _invalid(path, "missing fmt or data chunk")
    tag, channels, rate, bits = fmt
    frame_bytes = channels * max(bits // 8, 1)
    if len(data) % frame_bytes:
        raise _invalid(
            path,
            f"data length {len(data)} is not a whole number of {frame_bytes}-byte frames",
        )
    return WavHeader(rate, channels, bits, tag, len(data) // frame_bytes), data


def read_pcm16(path: Path) -> Pcm16:
    """Read a 16-bit PCM WAV as exact int16 samples; other formats raise `INVALID_INPUT`."""
    header, data = read_header_and_data(path)
    if header.format_tag != _FMT_PCM or header.bits != 16:
        raise _invalid(
            Path(path),
            f"expected PCM16, found format {header.format_tag} at {header.bits} bits",
        )
    samples = np.frombuffer(data, dtype="<i2").reshape(header.frames, header.channels)
    return Pcm16(header, samples)
