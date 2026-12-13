"""Build review diagnostics; audio paths use review.json's base and image paths use diagnostics.json's base."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
from scipy.signal import stft

from tide.common import TideError
from tide.common.constants import CHANNELS, SAMPLE_RATE
from tide.review.png import grey, viridis_like, write_png
from tide.review.wavio import read_pcm16

_N_FFT = 2_048
_HOP = 1_024
_PHASE_WINDOW = 4_800
_SPECTROGRAM_ROWS = 256
_SPECTROGRAM_MIN_HZ = 20.0
_SPECTROGRAM_MAX_HZ = 24_000.0
_DB_FLOOR = -100.0


def _error(code: str, path: Path, message: str, hint: str) -> TideError:
    return TideError(code, str(path), message, hint)


def _load_review(path: Path) -> dict[str, Any]:
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise _error(
            "IO_ERROR",
            path,
            f"cannot read review: {exc.strerror}",
            "Check the review path.",
        ) from exc
    try:
        document = json.loads(content)
    except json.JSONDecodeError as exc:
        raise _error(
            "INVALID_DOCUMENT",
            path,
            f"invalid review JSON: {exc.msg}",
            "Provide a valid review.json.",
        ) from exc
    if (
        not isinstance(document, dict)
        or document.get("version") != 1
        or not isinstance(document.get("profiles"), dict)
    ):
        raise _error(
            "INVALID_DOCUMENT",
            path,
            "review must be a version 1 document with profiles",
            "Provide a trace.v1 review.json.",
        )
    return document


def _waveform_columns(samples: np.ndarray, columns: int) -> list[list[float]]:
    frame_count = len(samples)
    values: list[list[float]] = []
    for column in range(columns):
        start = column * frame_count // columns
        end = (column + 1) * frame_count // columns
        if end <= start:
            start = min(
                frame_count - 1, ((2 * column + 1) * frame_count) // (2 * columns)
            )
            end = start + 1
        chunk = samples[start:end]
        values.append(
            [round(int(chunk.min()) / 32_768, 4), round(int(chunk.max()) / 32_768, 4)]
        )
    return values


def _waveform_image(columns: list[list[float]]) -> np.ndarray:
    height = 128
    image = np.full((height, len(columns), 3), 248, dtype=np.uint8)
    image[height // 2, :, :] = (210, 210, 210)
    for x, (minimum, maximum) in enumerate(columns):
        top = round((1.0 - maximum) * 0.5 * (height - 1))
        bottom = round((1.0 - minimum) * 0.5 * (height - 1))
        image[min(top, bottom) : max(top, bottom) + 1, x] = (35, 35, 35)
    return image


def _phase_measurements(
    samples: np.ndarray,
) -> tuple[list[float | None], float | None, float | None]:
    normalized = samples.astype(np.float64) / 32_768.0
    correlations: list[float | None] = []
    for start in range(0, len(normalized), _PHASE_WINDOW):
        window = normalized[start : start + _PHASE_WINDOW]
        left = window[:, 0] - np.mean(window[:, 0])
        right = window[:, 1] - np.mean(window[:, 1])
        left_energy = float(np.dot(left, left))
        right_energy = float(np.dot(right, right))
        denominator = np.sqrt(left_energy * right_energy)
        if denominator == 0:
            correlations.append(None)
        else:
            value = float(np.dot(left, right) / denominator)
            correlations.append(round(float(np.clip(value, -1.0, 1.0)), 6))

    left_rms = float(np.sqrt(np.mean(normalized[:, 0] ** 2)))
    right_rms = float(np.sqrt(np.mean(normalized[:, 1] ** 2)))
    mid = (normalized[:, 0] + normalized[:, 1]) * 0.5
    side = (normalized[:, 0] - normalized[:, 1]) * 0.5
    mid_rms = float(np.sqrt(np.mean(mid**2)))
    side_rms = float(np.sqrt(np.mean(side**2)))
    mid_side_db = (
        round(float(20.0 * np.log10(side_rms / mid_rms)), 4)
        if mid_rms and side_rms
        else None
    )
    balance_db = (
        round(float(20.0 * np.log10(left_rms / right_rms)), 4)
        if left_rms and right_rms
        else None
    )
    return correlations, mid_side_db, balance_db


def _phase_image(correlations: list[float | None]) -> np.ndarray:
    height = 129
    normalized = np.zeros((height, len(correlations)), dtype=np.float64)
    image = grey(normalized + 0.08)
    image[height // 2, :, :] = (175, 175, 175)
    for x, value in enumerate(correlations):
        if value is None:
            continue
        y = round((1.0 - value) * 0.5 * (height - 1))
        color = viridis_like(np.array([[(value + 1.0) * 0.5]]))[0, 0]
        image[min(y, height // 2) : max(y, height // 2) + 1, x] = color
    return image


def _time_reduce(power: np.ndarray, columns: int) -> np.ndarray:
    time_count = power.shape[1]
    output_count = min(columns, time_count)
    reduced = np.empty((power.shape[0], output_count), dtype=np.float64)
    for column in range(output_count):
        start = column * time_count // output_count
        end = (column + 1) * time_count // output_count
        reduced[:, column] = np.max(power[:, start:end], axis=1)
    return reduced


def _spectrogram(
    samples: np.ndarray, sample_rate: int, columns: int
) -> tuple[dict[str, Any], np.ndarray]:
    audio = samples.astype(np.float64) / 32_768.0
    if len(audio) < _N_FFT:
        audio = np.pad(audio, ((0, _N_FFT - len(audio)), (0, 0)))
    channel_spectra = []
    frequencies: np.ndarray | None = None
    for channel in range(CHANNELS):
        frequencies, _, spectrum = stft(
            audio[:, channel],
            fs=sample_rate,
            window="hann",
            nperseg=_N_FFT,
            noverlap=_N_FFT - _HOP,
            nfft=_N_FFT,
            boundary=None,
            padded=False,
        )
        channel_spectra.append(np.abs(spectrum) ** 2)
    assert frequencies is not None
    power = np.mean(np.stack(channel_spectra), axis=0)
    mean_power = np.mean(power, axis=1)
    total_power = float(np.sum(mean_power))
    if total_power == 0:
        centroid_hz = dominant_hz = rolloff_hz = None
    else:
        centroid_hz = round(float(np.dot(frequencies, mean_power) / total_power), 2)
        dominant_hz = round(float(frequencies[int(np.argmax(mean_power))]), 2)
        rolloff_index = int(
            np.searchsorted(np.cumsum(mean_power), total_power * 0.95, side="left")
        )
        rolloff_hz = round(
            float(frequencies[min(rolloff_index, len(frequencies) - 1)]), 2
        )

    reduced_power = _time_reduce(power, columns)
    image_frequencies = np.geomspace(
        _SPECTROGRAM_MIN_HZ, _SPECTROGRAM_MAX_HZ, _SPECTROGRAM_ROWS
    )
    image_power = np.vstack(
        [
            np.interp(image_frequencies, frequencies, reduced_power[:, column])
            for column in range(reduced_power.shape[1])
        ]
    ).T
    decibels = np.clip(
        10.0 * np.log10(np.maximum(image_power, 10.0 ** (_DB_FLOOR / 10.0))),
        _DB_FLOOR,
        0.0,
    )
    rgb = viridis_like(np.flipud((decibels - _DB_FLOOR) / -_DB_FLOOR))
    summary = {
        "n_fft": _N_FFT,
        "hop": _HOP,
        "window": "hann",
        "freq_bins": _SPECTROGRAM_ROWS,
        "db_range": [_DB_FLOOR, 0],
        "centroid_hz": centroid_hz,
        "dominant_hz": dominant_hz,
        "rolloff_95_hz": rolloff_hz,
    }
    return summary, rgb


def _relative_path(path: Path, base: Path) -> str:
    return Path(os.path.relpath(path.resolve(), base.resolve())).as_posix()


def _audio_entries(
    document: dict[str, Any], review_path: Path
) -> list[tuple[str, str, Path, str]]:
    result: list[tuple[str, str, Path, str]] = []
    for profile_name, profile in sorted(document["profiles"].items()):
        if not isinstance(profile_name, str) or not isinstance(profile, dict):
            raise _error(
                "INVALID_DOCUMENT",
                review_path,
                "profile entries must be named objects",
                "Check profiles in review.json.",
            )
        files: list[tuple[str, Any]] = [("mix", profile.get("mix"))]
        layers = profile.get("layers")
        if not isinstance(layers, dict):
            raise _error(
                "INVALID_DOCUMENT",
                review_path,
                f"profile {profile_name} must contain a layers object",
                "Check the review profile shape.",
            )
        files.extend(sorted(layers.items()))
        for layer_name, reference in files:
            if not isinstance(layer_name, str) or not isinstance(reference, str):
                raise _error(
                    "INVALID_DOCUMENT",
                    review_path,
                    f"profile {profile_name} has a non-path audio reference",
                    "Use relative WAV paths in review.json.",
                )
            if (
                "/" in profile_name
                or "\\" in profile_name
                or "/" in layer_name
                or "\\" in layer_name
            ):
                raise _error(
                    "INVALID_DOCUMENT",
                    review_path,
                    "profile and layer names cannot contain path separators",
                    "Use stable profile and layer identifiers.",
                )
            reference_path = Path(reference)
            if reference_path.is_absolute():
                raise _error(
                    "INVALID_DOCUMENT",
                    review_path,
                    f"profile {profile_name} has an absolute audio reference",
                    "Use a path relative to review.json.",
                )
            result.append(
                (
                    f"{profile_name}.{layer_name}",
                    f"{profile_name}_{layer_name}",
                    (review_path.parent / reference_path).resolve(),
                    reference_path.as_posix(),
                )
            )
    return result


def write_diagnostics(
    review: Path, out_dir: Path | None = None, *, columns: int = 800
) -> Path:
    """Write deterministic JSON and PNG diagnostics for a trace.v1 review."""
    review_path = Path(review)
    if isinstance(columns, bool) or not isinstance(columns, int) or columns < 1:
        raise _error(
            "INVALID_INPUT",
            review_path,
            "columns must be a positive integer",
            "Choose at least one output column.",
        )
    document = _load_review(review_path)
    output_root = Path(out_dir) if out_dir is not None else review_path.parent
    diagnostics_dir = output_root / "diagnostics"
    try:
        diagnostics_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise _error(
            "IO_ERROR",
            diagnostics_dir,
            f"cannot create diagnostics directory: {exc.strerror}",
            "Check output directory permissions.",
        ) from exc

    entries: dict[str, dict[str, Any]] = {}
    expected_frames = document.get("frames")
    expected_sample_rate = document.get("sample_rate")
    for key, filename, audio_path, file_reference in _audio_entries(
        document, review_path
    ):
        decoded = read_pcm16(audio_path)
        header = decoded.header
        if header.channels != CHANNELS or header.sample_rate != SAMPLE_RATE:
            raise _error(
                "INVALID_INPUT",
                audio_path,
                f"expected {CHANNELS}-channel {SAMPLE_RATE} Hz audio",
                "Use the review's PCM16 stereo 48 kHz WAV files.",
            )
        if expected_frames is not None and header.frames != expected_frames:
            raise _error(
                "INVALID_DOCUMENT",
                review_path,
                f"{key} has {header.frames} frames; review declares {expected_frames}",
                "Keep every review WAV aligned to the declared frame count.",
            )
        if (
            expected_sample_rate is not None
            and header.sample_rate != expected_sample_rate
        ):
            raise _error(
                "INVALID_DOCUMENT",
                review_path,
                f"{key} sample rate differs from the review",
                "Keep review metadata aligned with its WAV files.",
            )
        if header.frames < 1:
            raise _error(
                "INVALID_INPUT",
                audio_path,
                "diagnostics require at least one audio frame",
                "Provide a non-empty PCM16 WAV.",
            )

        waveform = _waveform_columns(decoded.samples, columns)
        correlations, mid_side_db, balance_db = _phase_measurements(decoded.samples)
        spectrogram, spectrogram_rgb = _spectrogram(
            decoded.samples, header.sample_rate, columns
        )
        image_refs: dict[str, str] = {}
        for kind, image in (
            ("waveform", _waveform_image(waveform)),
            ("spectrogram", spectrogram_rgb),
            ("phase", _phase_image(correlations)),
        ):
            image_path = diagnostics_dir / f"{filename}_{kind}.png"
            try:
                write_png(image_path, image)
            except OSError as exc:
                raise _error(
                    "IO_ERROR",
                    image_path,
                    f"cannot write diagnostic image: {exc.strerror}",
                    "Check output directory permissions.",
                ) from exc
            image_refs[kind] = image_path.name

        entries[key] = {
            "file": file_reference,
            "sha256": hashlib.sha256(audio_path.read_bytes()).hexdigest(),
            "frames": header.frames,
            "sample_rate": header.sample_rate,
            "waveform": {"columns": waveform, "image": image_refs["waveform"]},
            "spectrogram": {**spectrogram, "image": image_refs["spectrogram"]},
            "phase": {
                "window_frames": _PHASE_WINDOW,
                "correlation": correlations,
                "mid_side_db": mid_side_db,
                "balance_db": balance_db,
                "image": image_refs["phase"],
            },
            "units": {
                "waveform": "full_scale_amplitude_fraction",
                "spectrogram": "dBFS",
                "frequency": "Hz",
                "correlation": "dimensionless",
                "mid_side": "dB",
                "balance": "dB",
            },
        }

    result = {
        "version": 1,
        "review": _relative_path(review_path, diagnostics_dir),
        "target": document.get("target"),
        "generated_for_revision": document.get("generated_for_revision"),
        "entries": entries,
        "summary": {
            "file_count": len(entries),
            "profile_count": len(document["profiles"]),
        },
    }
    output_path = diagnostics_dir / "diagnostics.json"
    try:
        output_path.write_text(
            json.dumps(
                result, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            )
            + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        raise _error(
            "IO_ERROR",
            output_path,
            f"cannot write diagnostics JSON: {exc.strerror}",
            "Check output directory permissions.",
        ) from exc
    return output_path
