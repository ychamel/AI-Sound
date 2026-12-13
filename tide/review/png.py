"""Write deterministic RGB PNG images for compact review diagnostics."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_VIRIDIS_STOPS = np.array(
    [
        (68, 1, 84),
        (70, 50, 126),
        (54, 92, 141),
        (39, 127, 142),
        (31, 161, 135),
        (74, 193, 109),
        (160, 218, 57),
        (253, 231, 37),
    ],
    dtype=np.float64,
)


def _chunk(kind: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + kind
        + payload
        + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    )


def write_png(path: Path, rgb: np.ndarray) -> None:
    """Write an 8-bit RGB image with unfiltered rows and a valid PNG checksum."""
    image = np.asarray(rgb)
    if image.ndim != 3 or image.shape[2] != 3 or image.dtype != np.uint8:
        raise ValueError("RGB image must have shape (height, width, 3) and dtype uint8")
    height, width, _ = image.shape
    if height < 1 or width < 1:
        raise ValueError("PNG dimensions must be positive")
    rows = b"".join(b"\x00" + image[row].tobytes() for row in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    payload = (
        _PNG_SIGNATURE
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(rows, level=9))
        + _chunk(b"IEND", b"")
    )
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(payload)


def read_png_size(path: Path) -> tuple[int, int]:
    """Read and validate a PNG's signature and IHDR width and height."""
    data = Path(path).read_bytes()
    if len(data) < 33 or data[:8] != _PNG_SIGNATURE or data[12:16] != b"IHDR":
        raise ValueError("not a PNG with an IHDR chunk")
    length = struct.unpack_from(">I", data, 8)[0]
    if length != 13:
        raise ValueError("PNG IHDR chunk must be 13 bytes")
    width, height = struct.unpack_from(">II", data, 16)
    return width, height


def viridis_like(values01: np.ndarray) -> np.ndarray:
    """Map normalized values through a fixed eight-stop viridis-like palette."""
    values = np.clip(np.asarray(values01, dtype=np.float64), 0.0, 1.0)
    positions = values * (len(_VIRIDIS_STOPS) - 1)
    lower = np.floor(positions).astype(np.intp)
    upper = np.minimum(lower + 1, len(_VIRIDIS_STOPS) - 1)
    weight = (positions - lower)[..., np.newaxis]
    colors = _VIRIDIS_STOPS[lower] * (1.0 - weight) + _VIRIDIS_STOPS[upper] * weight
    return np.rint(colors).astype(np.uint8)


def grey(values01: np.ndarray) -> np.ndarray:
    """Map normalized values to equal red, green and blue intensities."""
    intensity = np.rint(
        np.clip(np.asarray(values01, dtype=np.float64), 0.0, 1.0) * 255
    ).astype(np.uint8)
    return np.repeat(intensity[..., np.newaxis], 3, axis=-1)
