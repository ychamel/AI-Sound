"""Measurements on raw, native-rate generation output."""

from typing import TypedDict

import numpy as np
from scipy.signal import welch


class AudioMetrics(TypedDict):
    peak: float | None
    rms_dbfs: float | None
    crest_db: float | None
    dc_left: float | None
    dc_right: float | None
    clipped_samples: int | None
    nan_samples: int
    infinite_samples: int
    silent: bool | None
    silence_ratio: float | None
    leading_silence_s: float | None
    trailing_silence_s: float | None
    centroid_hz: float | None
    stereo_correlation: float | None


def measure_audio(audio: np.ndarray, rate: int) -> AudioMetrics:
    """Analyze stereo audio before PCM quantization. Undefined metrics are null."""
    if audio.ndim != 2 or audio.shape[1] != 2 or len(audio) == 0 or rate <= 0:
        raise ValueError("Expected nonempty stereo audio and a positive sample rate")
    samples = np.asarray(audio, dtype=np.float64)
    nan_count = int(np.count_nonzero(np.isnan(samples)))
    infinity_count = int(np.count_nonzero(np.isinf(samples)))
    metrics: AudioMetrics = {
        "peak": None,
        "rms_dbfs": None,
        "crest_db": None,
        "dc_left": None,
        "dc_right": None,
        "clipped_samples": None,
        "nan_samples": nan_count,
        "infinite_samples": infinity_count,
        "silent": None,
        "silence_ratio": None,
        "leading_silence_s": None,
        "trailing_silence_s": None,
        "centroid_hz": None,
        "stereo_correlation": None,
    }
    if nan_count or infinity_count:
        return metrics

    absolute = np.abs(samples)
    peak = float(absolute.max())
    rms = float(np.sqrt(np.mean(samples**2)))
    dc_left, dc_right = samples.mean(axis=0)
    # A frame is active when either channel exceeds -60 dBFS.
    active = np.flatnonzero(absolute.max(axis=1) > 0.001)
    leading = int(active[0]) if active.size else len(samples)
    trailing = len(samples) - 1 - int(active[-1]) if active.size else len(samples)
    centered = samples - (dc_left, dc_right)
    left, right = centered.T
    norm = float(np.linalg.norm(left) * np.linalg.norm(right))
    frequencies, power = welch(
        samples, fs=rate, nperseg=min(2048, len(samples)), axis=0
    )
    channel_power = power.sum(axis=1)
    total_power = float(channel_power.sum())
    return {
        "peak": peak,
        "rms_dbfs": float(20 * np.log10(rms)) if rms else None,
        "crest_db": float(20 * np.log10(peak / rms)) if rms else None,
        "dc_left": float(dc_left),
        "dc_right": float(dc_right),
        "clipped_samples": int(np.count_nonzero(absolute >= 1)),
        "nan_samples": nan_count,
        "infinite_samples": infinity_count,
        "silent": not bool(active.size),
        "silence_ratio": 1 - active.size / len(samples),
        "leading_silence_s": leading / rate,
        "trailing_silence_s": trailing / rate,
        "centroid_hz": float(frequencies @ channel_power / total_power)
        if total_power
        else None,
        "stereo_correlation": float(np.clip(left @ right / norm, -1, 1))
        if norm
        else None,
    }
