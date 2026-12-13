"""Measure decoded audio levels, loudness, timing, and alignment."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TypeAlias, cast

import numpy as np
from scipy import signal

from tide.common import TideError
from tide.common.constants import CHANNELS, SAMPLE_RATE
from tide.review.wavio import WavHeader, read_header_and_data

Doc: TypeAlias = dict[str, object]


@dataclass(frozen=True)
class Thresholds:
    """Default limits used by the audio measurement checks."""

    peak_warning_dbfs: float = -1.0
    peak_failure_dbfs: float = -0.1
    dc_offset_warning_fs: float = 0.002
    dc_offset_failure_fs: float = 0.02
    loop_seam_ratio: float = 6.0
    layer_sum_lsb: int = 3
    onset_frames: int = 48
    lufs_absolute_gate: float = -70.0
    lufs_relative_gate: float = -10.0


_LIMITS = Thresholds()
_PCM_MAX = 32768.0
_LOUDNESS_BIAS = -0.691
_WINDOW_FRAMES = int(SAMPLE_RATE * 0.4)
_HOP_FRAMES = int(SAMPLE_RATE * 0.1)


def _issue(
    code: str,
    frame_range: tuple[int, int],
    value: object,
    threshold: object,
    unit: str,
    message: str,
    file: str | None = None,
) -> Doc:
    return {
        "code": code,
        "file": file,
        "range": [frame_range[0], frame_range[1]],
        "value": value,
        "threshold": threshold,
        "unit": unit,
        "message": message,
    }


def _stereo(samples: np.ndarray) -> np.ndarray:
    values = np.asarray(samples)
    if values.ndim != 2 or values.shape[1] != CHANNELS:
        raise ValueError("samples must have shape (frames, 2)")
    if values.dtype == np.int16:
        return values.astype(np.float64) / _PCM_MAX
    if np.issubdtype(values.dtype, np.floating):
        return values.astype(np.float64)
    raise TypeError("samples must be int16 PCM or normalized floats")


def _pcm_lsb(samples: np.ndarray) -> np.ndarray:
    values = np.asarray(samples)
    _stereo(values)
    return (
        values.astype(np.float64)
        if values.dtype == np.int16
        else values.astype(np.float64) * _PCM_MAX
    )


def _dbfs(value: float) -> float | None:
    return float(20 * np.log10(value)) if value > 0 else None


def _report(
    method: str, unit: str, frame_range: tuple[int, int], **values: object
) -> Doc:
    report: Doc = {"method": method, "unit": unit, "range": list(frame_range)}
    report.update(values)
    report.setdefault("issues", [])
    return report


def _issues(report: Doc) -> list[Doc]:
    return cast(list[Doc], report["issues"])


def _file_issues(report: Doc, file: str) -> list[Doc]:
    return [{**issue, "file": file} for issue in _issues(report)]


def _format_issues(header: WavHeader, expected_frames: int | None) -> list[Doc]:
    frames = header.frames
    frame_range = (0, max(frames, 0))
    checks = (
        ("FORMAT_SAMPLE_RATE", header.sample_rate, SAMPLE_RATE, "Hz"),
        ("FORMAT_CHANNELS", header.channels, CHANNELS, "channels"),
        ("FORMAT_BITS", header.bits, 16, "bits"),
        ("FORMAT_TAG", header.format_tag, 1, "format tag"),
    )
    issues = [
        _issue(
            code, frame_range, value, threshold, unit, f"expected {threshold} {unit}"
        )
        for code, value, threshold, unit in checks
        if value != threshold
    ]
    if expected_frames is not None and frames != expected_frames:
        issues.append(
            _issue(
                "FORMAT_FRAME_COUNT",
                frame_range,
                frames,
                expected_frames,
                "frames",
                "frame count does not match expected length",
            )
        )
    return issues


def format_check(header: WavHeader, expected_frames: int | None = None) -> Doc:
    """Check the PCM format fields and optional exact frame count."""
    frames = header.frames
    frame_range = (0, max(frames, 0))
    issues = _format_issues(header, expected_frames)
    return _report(
        "wav_header",
        "frames",
        frame_range,
        valid=not issues,
        frames=frames,
        issues=issues,
    )


def peak(samples: np.ndarray) -> Doc:
    """Measure sample peak and flag low headroom or consecutive full-scale samples."""
    values = _stereo(samples)
    count = len(values)
    magnitudes = np.max(np.abs(values), axis=1) if count else np.empty(0)
    frame = int(np.argmax(magnitudes)) if count else None
    maximum = float(magnitudes[frame]) if frame is not None else 0.0
    dbfs = _dbfs(maximum)
    report = _report("sample_peak", "dBFS", (0, count), peak_dbfs=dbfs, frame=frame)
    affected = (frame, frame + 1) if frame is not None else (0, 0)
    if dbfs is not None and dbfs >= _LIMITS.peak_failure_dbfs:
        _issues(report).append(
            _issue(
                "PEAK_LIMIT",
                affected,
                dbfs,
                _LIMITS.peak_failure_dbfs,
                "dBFS",
                "sample peak is at the failure limit",
            )
        )
    elif dbfs is not None and dbfs > _LIMITS.peak_warning_dbfs:
        _issues(report).append(
            _issue(
                "PEAK_HEADROOM",
                affected,
                dbfs,
                _LIMITS.peak_warning_dbfs,
                "dBFS",
                "sample peak leaves less than 1 dB of headroom",
            )
        )
    return _clip_issue(report, values)


def _clip_issue(report: Doc, values: np.ndarray) -> Doc:
    if len(values) < 2:
        return report
    full_scale = (values >= (1 - 1 / _PCM_MAX)) | (values <= -1.0)
    candidates = np.argwhere(full_scale[:-1] & full_scale[1:])
    if candidates.size:
        frame, channel = (int(item) for item in candidates[0])
        _issues(report).append(
            _issue(
                "CLIPPING",
                (frame, frame + 2),
                2,
                2,
                "frames",
                f"channel {channel} has consecutive full-scale samples",
            )
        )
    return report


def dc_offset(samples: np.ndarray) -> Doc:
    """Warn above 0.002 FS and fail above 0.02 FS in absolute channel mean."""
    values = _stereo(samples)
    count = len(values)
    offsets = np.mean(values, axis=0).tolist() if count else [None, None]
    report = _report("channel_mean", "FS", (0, count), offsets=offsets)
    for channel, offset in enumerate(offsets):
        if offset is None or abs(offset) <= _LIMITS.dc_offset_warning_fs:
            continue
        failed = abs(offset) > _LIMITS.dc_offset_failure_fs
        _issues(report).append(
            _issue(
                "DC_OFFSET" if failed else "DC_OFFSET_WARNING",
                (0, count),
                abs(offset),
                _LIMITS.dc_offset_failure_fs
                if failed
                else _LIMITS.dc_offset_warning_fs,
                "FS",
                f"channel {channel} exceeds the DC offset threshold",
            )
        )
    return report


def passages(
    samples: np.ndarray, window: int = _WINDOW_FRAMES, floor_dbfs: float = -60.0
) -> Doc:
    """Merge adjacent windows whose stereo RMS exceeds the passage floor."""
    values = _stereo(samples)
    if window < 1:
        raise ValueError("window must be positive")
    count = len(values)
    found: list[list[int]] = []
    for start in range(0, count, window):
        end = min(start + window, count)
        level = _dbfs(float(np.sqrt(np.mean(np.square(values[start:end])))))
        if level is not None and level > floor_dbfs:
            if found and found[-1][1] == start:
                found[-1][1] = end
            else:
                found.append([start, end])
    return _report(
        "rms_window_gate",
        "frames",
        (0, count),
        passages=found,
        window_frames=window,
        floor_dbfs=floor_dbfs,
    )


def rms_dbfs(
    samples: np.ndarray, ranges: list[tuple[int, int]] | list[list[int]]
) -> Doc:
    """Measure RMS dBFS over each supplied passage range."""
    values = _stereo(samples)
    measured: list[Doc] = []
    for start, end in ranges:
        if start < 0 or end < start or end > len(values):
            raise ValueError("passage range must be within the audio frames")
        rms = (
            float(np.sqrt(np.mean(np.square(values[start:end]))))
            if end > start
            else 0.0
        )
        measured.append({"range": [start, end], "rms_dbfs": _dbfs(rms), "unit": "dBFS"})
    frame_range = (
        min((r[0] for r in ranges), default=0),
        max((r[1] for r in ranges), default=0),
    )
    return _report("rms", "dBFS", frame_range, passages=measured)


def _k_weight_sos() -> np.ndarray:
    gain = 10 ** (3.9997 / 20)
    k = np.tan(np.pi * 1681.97 / SAMPLE_RATE)
    q = 0.7071
    denom = 1 + k / q + k * k
    v_b = gain**0.4996667741545416
    shelf = [
        (gain + v_b * k / q + k * k) / denom,
        2 * (k * k - gain) / denom,
        (gain - v_b * k / q + k * k) / denom,
        1.0,
        2 * (k * k - 1) / denom,
        (1 - k / q + k * k) / denom,
    ]
    k = np.tan(np.pi * 38.135 / SAMPLE_RATE)
    q = 0.5003
    denom = 1 + k / q + k * k
    high_pass = [
        1 / denom,
        -2 / denom,
        1 / denom,
        1.0,
        2 * (k * k - 1) / denom,
        (1 - k / q + k * k) / denom,
    ]
    return np.asarray([shelf, high_pass], dtype=np.float64)


def lufs_integrated(samples: np.ndarray) -> Doc:
    """Measure integrated stereo loudness using BS.1770-4 K-weighting and gates."""
    values = _stereo(samples)
    count = len(values)
    report = _report(
        "ITU-R BS.1770-4 integrated loudness", "LUFS", (0, count), lufs_integrated=None
    )
    if count < _WINDOW_FRAMES:
        return report
    weighted = signal.sosfilt(_k_weight_sos(), values, axis=0)
    starts = range(0, count - _WINDOW_FRAMES + 1, _HOP_FRAMES)
    energies = np.asarray(
        [
            np.mean(np.square(weighted[start : start + _WINDOW_FRAMES]), axis=0).sum()
            for start in starts
        ]
    )
    levels = _LOUDNESS_BIAS + 10 * np.log10(np.maximum(energies, np.finfo(float).tiny))
    absolute = energies[levels >= _LIMITS.lufs_absolute_gate]
    if absolute.size:
        gate = float(np.mean(absolute) * 10 ** (_LIMITS.lufs_relative_gate / 10))
        gated = energies[(levels >= _LIMITS.lufs_absolute_gate) & (energies >= gate)]
        if gated.size:
            report["lufs_integrated"] = float(
                _LOUDNESS_BIAS + 10 * np.log10(np.mean(gated))
            )
    return report


def onset(
    samples: np.ndarray,
    threshold_dbfs: float = -60.0,
    search: tuple[int, int | None] = (0, None),
) -> Doc:
    """Find the first frame after search start that exceeds the sample threshold."""
    values = _stereo(samples)
    start, requested_end = search
    end = len(values) if requested_end is None else requested_end
    if start < 0 or end < start or end > len(values):
        raise ValueError("search range must be within the audio frames")
    threshold = 10 ** (threshold_dbfs / 20)
    crossings = np.flatnonzero(np.max(np.abs(values[start:end]), axis=1) > threshold)
    frame = int(start + crossings[0]) if crossings.size else None
    return _report(
        "sample_threshold",
        "frames",
        (start, end),
        frame=frame,
        threshold_dbfs=threshold_dbfs,
    )


def check_onset(
    measured: int | Doc, expected: int, tol: int = _LIMITS.onset_frames
) -> Doc:
    """Compare a measured onset frame with its expected frame and tolerance."""
    candidate = measured.get("frame") if isinstance(measured, Mapping) else measured
    frame = int(candidate) if isinstance(candidate, (int, np.integer)) else None
    passed = frame is not None and abs(frame - expected) <= tol
    coverage = (max(0, expected - tol), expected + tol + 1)
    report = _report(
        "onset_tolerance",
        "frames",
        coverage,
        measured=frame,
        expected=expected,
        tolerance_frames=tol,
        passed=passed,
    )
    if not passed:
        _issues(report).append(
            _issue(
                "ONSET_MISMATCH",
                coverage,
                frame,
                expected,
                "frames",
                f"onset must be within {tol} frames of expected frame",
            )
        )
    return report


def loop_seam(samples: np.ndarray, loop: tuple[int, int]) -> Doc:
    """Compare a loop's wrap discontinuity with nearby within-loop sample steps."""
    raw = _pcm_lsb(samples)
    start, end = loop
    if start < 0 or end > len(raw) or end - start < 2:
        raise ValueError("loop must contain at least two frames within the audio")
    seam_steps = np.abs(raw[end - 1] - raw[start])
    radius = 2048
    left = np.abs(np.diff(raw[start : min(end, start + radius + 1)], axis=0)).reshape(
        -1
    )
    right = np.abs(np.diff(raw[max(start, end - radius - 1) : end], axis=0)).reshape(-1)
    nearby = np.concatenate((left, right))
    reference = float(np.percentile(nearby, 99)) if nearby.size else 0.0
    ratio = float(np.max(seam_steps) / max(reference, 1.0))
    report = _report(
        "loop_seam_step_ratio",
        "ratio",
        (start, end),
        loop=[start, end],
        seam_step_lsb=seam_steps.tolist(),
        reference_p99_lsb=reference,
        ratio=ratio,
    )
    if ratio > _LIMITS.loop_seam_ratio:
        _issues(report).append(
            _issue(
                "LOOP_SEAM",
                (start, end),
                ratio,
                _LIMITS.loop_seam_ratio,
                "ratio",
                "loop seam step exceeds the nearby 99th percentile",
            )
        )
    return report


def layer_sum_error(mix: np.ndarray, layers: list[np.ndarray]) -> Doc:
    """Compare a mix with the clipped PCM16 sum of its layers."""
    mix_lsb = _pcm_lsb(mix)
    count = len(mix_lsb)
    summed = np.zeros_like(mix_lsb)
    for layer in layers:
        values = _pcm_lsb(layer)
        if values.shape != mix_lsb.shape:
            raise ValueError("mix and layers must have matching stereo frame shapes")
        summed += values
    expected = np.rint(np.clip(summed, -_PCM_MAX, _PCM_MAX - 1)).astype(np.int64)
    actual = np.rint(mix_lsb).astype(np.int64)
    error = int(np.max(np.abs(actual - expected))) if count else 0
    report = _report("clipped_int16_layer_sum", "LSB", (0, count), max_error_lsb=error)
    if error > _LIMITS.layer_sum_lsb:
        _issues(report).append(
            _issue(
                "LAYER_SUM_ERROR",
                (0, count),
                error,
                _LIMITS.layer_sum_lsb,
                "LSB",
                "mix differs from the clipped layer sum",
            )
        )
    return report


def _frame_rate(value: object) -> tuple[int, int]:
    if isinstance(value, WavHeader):
        return value.frames, value.sample_rate
    if isinstance(value, Mapping):
        return int(value["frames"]), int(value.get("sample_rate", SAMPLE_RATE))
    if isinstance(value, (int, np.integer)):
        return int(value), SAMPLE_RATE
    raise TypeError("alignment entries must be frame counts or WAV header details")


def _alignment_issues(name: str, frames: int, rate: int, expected: int) -> list[Doc]:
    issues: list[Doc] = []
    frame_range = (0, max(frames, expected, 0))
    if frames != expected:
        issues.append(
            _issue(
                "ALIGNMENT_FRAME_COUNT",
                frame_range,
                frames,
                expected,
                "frames",
                f"{name} has the wrong frame count",
                name,
            )
        )
    if rate != SAMPLE_RATE:
        issues.append(
            _issue(
                "ALIGNMENT_SAMPLE_RATE",
                frame_range,
                rate,
                SAMPLE_RATE,
                "Hz",
                f"{name} has the wrong sample rate",
                name,
            )
        )
    return issues


def alignment(frames_by_file: Mapping[str, object], expected: int) -> Doc:
    """Check that every file has the expected frame count at the shared sample rate."""
    files: dict[str, Doc] = {}
    issues: list[Doc] = []
    for name, details in frames_by_file.items():
        frames, rate = _frame_rate(details)
        files[name] = {"frames": frames, "sample_rate": rate}
        issues.extend(_alignment_issues(name, frames, rate, expected))
    return _report(
        "file_alignment",
        "frames",
        (0, max(expected, 0)),
        expected_frames=expected,
        files=files,
        issues=issues,
    )


def _measurement_file_error(path: str, error: TideError) -> Doc:
    issue = _issue(
        error.code,
        (0, 0),
        error.code,
        "readable PCM WAV",
        "format",
        error.message,
        path,
    )
    return {
        "method": "measure_file",
        "unit": "frames",
        "range": [0, 0],
        "file": path,
        "frames": None,
        "measurements": {},
        "issues": [issue],
    }


def _file_result(
    path: str, header: WavHeader, measurements: dict[str, Doc], issues: list[Doc]
) -> Doc:
    return {
        "method": "measure_file",
        "unit": "frames",
        "range": [0, max(header.frames, 0)],
        "file": path,
        "frames": header.frames,
        "sample_rate": header.sample_rate,
        "measurements": measurements,
        "issues": issues,
    }


def _decoded_measurements(
    samples: np.ndarray, loop: tuple[int, int] | None, expected_onset: int | None
) -> dict[str, Doc]:
    measurements: dict[str, Doc] = {
        "peak": peak(samples),
        "dc_offset": dc_offset(samples),
    }
    passage_report = passages(samples)
    measurements["passages"] = passage_report
    measurements["rms"] = rms_dbfs(
        samples, cast(list[list[int]], passage_report["passages"])
    )
    measurements["lufs"] = lufs_integrated(samples)
    onset_report = onset(samples)
    measurements["onset"] = onset_report
    if loop is not None:
        measurements["loop_seam"] = loop_seam(samples, loop)
    if expected_onset is not None:
        measurements["onset_check"] = check_onset(onset_report, expected_onset)
    return measurements


def measure_file(
    path: str | Path,
    *,
    expected_frames: int | None = None,
    loop: tuple[int, int] | None = None,
    expected_onset: int | None = None,
) -> Doc:
    """Read one WAV and return its format and decoded-sample measurements."""
    filename = str(path)
    try:
        header, data = read_header_and_data(Path(path))
    except TideError as error:
        return _measurement_file_error(filename, error)
    format_report = format_check(header, expected_frames)
    measurements: dict[str, Doc] = {"format": format_report}
    if header.format_tag != 1 or header.bits != 16 or header.channels != CHANNELS:
        return _file_result(
            filename, header, measurements, _file_issues(format_report, filename)
        )
    samples = np.frombuffer(data, dtype="<i2").reshape(header.frames, CHANNELS)
    measurements.update(_decoded_measurements(samples, loop, expected_onset))
    issues = [
        issue
        for report in measurements.values()
        for issue in _file_issues(report, filename)
    ]
    return _file_result(filename, header, measurements, issues)
