"""Cheap deterministic spectral descriptors for similarity (mono mix, native rate)."""

from __future__ import annotations

import math

import numpy as np

# Distance is Euclidean after each descriptor is divided by its listed scale.
DISTANCE_SCALES = {
    "rms_db": 20.0,
    "crest_db": 20.0,
    "log2_centroid_hz": 1.5,
    "log2_rolloff_hz": 1.5,
    "spectral_flatness": 0.25,
    "zero_crossings_per_second": 1000.0,
    "octave_band_1": 0.5,
    "octave_band_2": 0.5,
    "octave_band_3": 0.5,
    "octave_band_4": 0.5,
    "octave_band_5": 0.5,
    "octave_band_6": 0.5,
}


def describe(rate: int, audio: np.ndarray) -> list[float]:
    """Return RMS, crest, spectral, crossing and six rate-scaled band descriptors."""
    if isinstance(rate, bool) or not isinstance(rate, int) or rate < 1:
        raise ValueError("rate must be a positive integer")

    samples = np.asarray(audio, dtype=np.float64)
    if samples.ndim == 1:
        mono = samples
    elif samples.ndim == 2 and samples.shape[1] > 0:
        mono = samples.mean(axis=1)
    else:
        raise ValueError("audio must have shape (frames,) or (frames, channels)")
    mono = np.nan_to_num(mono, copy=False)

    if mono.size == 0:
        return [-120.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]

    peak = float(np.max(np.abs(mono)))
    rms = float(np.sqrt(np.mean(np.square(mono))))
    rms_db = max(-120.0, 20.0 * math.log10(max(rms, 1e-6)))
    crest_db = 20.0 * math.log10(peak / rms) if peak > 0.0 and rms > 0.0 else 0.0

    windowed = mono * np.hanning(mono.size)
    spectrum = np.abs(np.fft.rfft(windowed))
    frequencies = np.fft.rfftfreq(mono.size, d=1.0 / rate)
    if spectrum.size > 1:
        spectrum = spectrum[1:]
        frequencies = frequencies[1:]
    power = np.square(spectrum)
    total_power = float(power.sum())

    if total_power > 0.0:
        magnitude_sum = float(spectrum.sum())
        centroid = float(np.dot(frequencies, spectrum) / magnitude_sum)
        rolloff_index = min(
            int(np.searchsorted(np.cumsum(power), total_power * 0.85)),
            frequencies.size - 1,
        )
        rolloff = float(frequencies[rolloff_index])
        mean_magnitude = float(spectrum.mean())
        flatness = (
            float(np.exp(np.log(np.maximum(spectrum, 1e-12)).mean()) / mean_magnitude)
            if mean_magnitude > 0.0
            else 0.0
        )
    else:
        centroid = rolloff = flatness = 0.0

    centroid_log2 = math.log2(max(centroid, 1.0))
    rolloff_log2 = math.log2(max(rolloff, 1.0))
    crossing_rate = (
        float(np.count_nonzero(np.signbit(mono[1:]) != np.signbit(mono[:-1])))
        * rate
        / (mono.size - 1)
        if mono.size > 1
        else 0.0
    )

    band_fractions = [0.0] * 6
    if total_power > 0.0:
        ceiling = min(rate / 2.0, 24_000.0)
        edges = np.geomspace(ceiling / 64.0, ceiling, num=7)
        for band in range(6):
            in_band = (frequencies >= edges[band]) & (
                frequencies < edges[band + 1]
                if band < 5
                else frequencies <= edges[band + 1]
            )
            band_fractions[band] = float(power[in_band].sum() / total_power)

    return [
        rms_db,
        crest_db,
        centroid_log2,
        rolloff_log2,
        flatness,
        crossing_rate,
        *band_fractions,
    ]


def distance(a: list[float], b: list[float]) -> float:
    """Return Euclidean distance after dividing each descriptor by its fixed scale."""
    if len(a) != len(DISTANCE_SCALES) or len(b) != len(DISTANCE_SCALES):
        raise ValueError("descriptors must contain exactly 12 values")
    scales = tuple(DISTANCE_SCALES.values())
    return math.sqrt(
        sum(
            ((float(left) - float(right)) / scale) ** 2
            for left, right, scale in zip(a, b, scales, strict=True)
        )
    )
