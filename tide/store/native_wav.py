"""Native WAV facts and writing: header inspection and PCM24 archival writer."""

from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

from tide.common import TideError

_PCM = 0x0001
_FLOAT = 0x0003
_EXTENSIBLE = 0xFFFE
_PCM_GUID = bytes.fromhex("0100000000001000800000aa00389b71")
_FLOAT_GUID = bytes.fromhex("0300000000001000800000aa00389b71")


def _invalid(
    path: Path,
    message: str,
    hint: str = "Provide a valid PCM or IEEE-float RIFF/WAVE file.",
) -> TideError:
    return TideError("INVALID_INPUT", str(path), message, hint)


def wav_format(path: Path) -> dict[str, int | str]:
    """Header facts `{rate, channels, bit_depth, format("pcm"|"float"), frames}`; raises INVALID_INPUT."""
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise TideError(
            "IO_ERROR",
            str(path),
            f"cannot read WAV: {exc.strerror}",
            "Check the input path.",
        ) from exc

    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise _invalid(path, "not a RIFF/WAVE file")
    riff_end = 8 + struct.unpack_from("<I", data, 4)[0]
    if riff_end < 12 or riff_end > len(data):
        raise _invalid(path, "RIFF size is truncated or invalid")

    fmt: bytes | None = None
    body: bytes | None = None
    position = 12
    while position + 8 <= riff_end:
        chunk_id = data[position : position + 4]
        chunk_size = struct.unpack_from("<I", data, position + 4)[0]
        chunk_start = position + 8
        chunk_end = chunk_start + chunk_size
        padded_end = chunk_end + (chunk_size & 1)
        if padded_end > riff_end:
            raise _invalid(path, "WAV chunk extends beyond the RIFF container")
        chunk = data[chunk_start:chunk_end]
        if chunk_id == b"fmt ":
            if fmt is not None:
                raise _invalid(path, "duplicate fmt chunk")
            fmt = chunk
        elif chunk_id == b"data":
            if body is not None:
                raise _invalid(path, "duplicate data chunk")
            body = chunk
        position = padded_end
    if position != riff_end:
        raise _invalid(path, "incomplete WAV chunk header")
    if fmt is None or body is None or len(fmt) < 16:
        raise _invalid(path, "missing or short fmt/data chunk")

    tag, channels, rate, byte_rate, block_align, bit_depth = struct.unpack_from(
        "<HHIIHH", fmt
    )
    if tag == _EXTENSIBLE:
        if len(fmt) < 40:
            raise _invalid(path, "short WAVE_FORMAT_EXTENSIBLE fmt chunk")
        extension_size = struct.unpack_from("<H", fmt, 16)[0]
        valid_bits = struct.unpack_from("<H", fmt, 18)[0]
        if extension_size < 22 or 18 + extension_size > len(fmt):
            raise _invalid(path, "invalid WAVE_FORMAT_EXTENSIBLE extension")
        subformat = fmt[24:40]
        if subformat == _PCM_GUID:
            tag = _PCM
        elif subformat == _FLOAT_GUID:
            tag = _FLOAT
        else:
            raise _invalid(path, "unsupported WAVE_FORMAT_EXTENSIBLE subformat")
        if valid_bits < 1 or valid_bits > bit_depth:
            raise _invalid(path, "invalid WAVE_FORMAT_EXTENSIBLE valid bit count")

    if channels < 1 or rate < 1:
        raise _invalid(path, "channel count and sample rate must be positive")
    if tag == _PCM:
        supported_depths: tuple[int, ...] = (8, 16, 24, 32)
        format_name = "pcm"
    elif tag == _FLOAT:
        supported_depths = (32, 64)
        format_name = "float"
    else:
        raise _invalid(path, f"unsupported WAV format tag {tag}")
    if bit_depth not in supported_depths:
        raise _invalid(path, f"unsupported {format_name} bit depth {bit_depth}")

    bytes_per_sample = bit_depth // 8
    expected_align = channels * bytes_per_sample
    if block_align != expected_align or byte_rate != rate * expected_align:
        raise _invalid(path, "inconsistent WAV block alignment or byte rate")
    if len(body) % block_align:
        raise _invalid(path, "data chunk does not contain a whole number of frames")

    return {
        "rate": rate,
        "channels": channels,
        "bit_depth": bit_depth,
        "format": format_name,
        "frames": len(body) // block_align,
    }


def write_native(path: Path, rate: int, audio: np.ndarray) -> None:
    """Write `(frames, channels)` float audio as 24-bit PCM WAV at `rate` (no resample, no normalization, no clipping: raise INVALID_INPUT beyond [-1, 1])."""
    path = Path(path)
    if (
        not isinstance(rate, (int, np.integer))
        or isinstance(rate, (bool, np.bool_))
        or not 1 <= int(rate) <= 0xFFFFFFFF
    ):
        raise _invalid(
            path,
            "sample rate must be a positive 32-bit integer",
            "Pass the native WAV sample rate.",
        )
    rate = int(rate)

    try:
        raw_audio = np.asarray(audio)
    except (TypeError, ValueError) as exc:
        raise _invalid(
            path,
            "audio must be a rectangular numeric array",
            "Pass a two-dimensional real-valued audio array.",
        ) from exc
    if (
        raw_audio.ndim != 2
        or raw_audio.shape[1] < 1
        or not np.issubdtype(raw_audio.dtype, np.number)
        or np.iscomplexobj(raw_audio)
    ):
        raise _invalid(
            path,
            f"audio shape {raw_audio.shape} is not (frames, channels)",
            "Pass a two-dimensional real-valued audio array.",
        )
    try:
        samples = raw_audio.astype(np.float64, copy=False)
    except (TypeError, ValueError, OverflowError) as exc:
        raise _invalid(
            path,
            "audio must contain real numeric samples",
            "Pass a numeric audio array.",
        ) from exc
    if not np.isfinite(samples).all():
        raise _invalid(
            path, "audio contains NaN or infinity", "Fix the producing stage."
        )
    if np.any(samples < -1.0) or np.any(samples > 1.0):
        raise _invalid(
            path, "audio samples are outside [-1, 1]", "Bound the audio before ingest."
        )

    channels = int(samples.shape[1])
    frames = int(samples.shape[0])
    block_align = channels * 3
    data_size = frames * block_align
    padding_size = data_size & 1
    if (
        block_align > 0xFFFF
        or data_size > 0xFFFFFFFF - 36 - padding_size
        or rate * block_align > 0xFFFFFFFF
    ):
        raise _invalid(
            path,
            "audio is too large for a RIFF/WAVE file",
            "Use a shorter clip or fewer channels.",
        )

    # The positive endpoint maps to the largest representable signed PCM24 value.
    quantized = (
        np.rint(samples * (1 << 23)).clip(-(1 << 23), (1 << 23) - 1).astype(np.int32)
    )
    unsigned = quantized.reshape(-1).astype(np.uint32) & 0xFFFFFF
    payload = np.empty((unsigned.size, 3), dtype=np.uint8)
    payload[:, 0] = unsigned & 0xFF
    payload[:, 1] = (unsigned >> 8) & 0xFF
    payload[:, 2] = (unsigned >> 16) & 0xFF
    body = payload.tobytes() + (b"\x00" if padding_size else b"")
    header = (
        b"RIFF"
        + struct.pack("<I", 36 + len(body))
        + b"WAVEfmt "
        + struct.pack(
            "<IHHIIHH", 16, _PCM, channels, rate, rate * block_align, block_align, 24
        )
        + b"data"
        + struct.pack("<I", data_size)
    )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(header + body)
    except OSError as exc:
        raise TideError(
            "IO_ERROR",
            str(path),
            f"cannot write WAV: {exc.strerror}",
            "Check the output directory.",
        ) from exc
