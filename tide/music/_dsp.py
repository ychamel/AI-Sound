"""Stereo oscillators and native-rate sample playback for the music patches."""

from __future__ import annotations

from collections.abc import Callable
from fractions import Fraction

import numpy as np
from scipy.signal import resample_poly

from tide.common import TideError

Reader = Callable[[str], tuple[int, np.ndarray]]


def sample(
    reader: Reader | None, source_id: str, semitones: int, rate: int
) -> np.ndarray:
    """Combine transposition and rate conversion so high native partials can pitch down."""
    path = "#/instruments/sampler/source_id"
    try:
        if reader is None:
            raise KeyError(source_id)
        native_rate, audio = reader(source_id)
    except (KeyError, OSError) as exc:
        raise TideError(
            "MISSING_SOURCE", path, "Cannot read sample", "Provide a readable source"
        ) from exc
    if audio.ndim != 2 or audio.shape[1] not in (1, 2):
        raise TideError(
            "INVALID_DOCUMENT", path, "Unsupported channel count", "Use mono or stereo"
        )
    if native_rate <= 0 or not len(audio) or not np.isfinite(audio).all():
        raise TideError(
            "MISSING_SOURCE",
            path,
            "Unusable audio",
            "Supply finite audio at a positive rate",
        )
    ratio = Fraction(
        Fraction(rate, native_rate) / 2 ** (semitones / 12)
    ).limit_denominator(1000)
    if ratio.numerator == 0:
        raise TideError(
            "INVALID_INPUT",
            path,
            "Pitch ratio too small",
            "Reduce upward transposition",
        )
    pitched = resample_poly(audio, ratio.numerator, ratio.denominator, axis=0)
    return np.broadcast_to(pitched, (len(pitched), 2))


def ringing(
    patch: str,
    t: np.ndarray,
    hz: float,
    rate: int,
    settings: dict[str, float],
    seed: int,
    decay: np.ndarray,
) -> np.ndarray:
    """Let the brighter modes die away before the fundamental."""
    rng = np.random.Generator(np.random.PCG64(seed))
    ratios: tuple[float, ...]
    if patch == "pluck":
        color = settings["brightness"]
        ratios = (1, 2, 3, 4, 5, 6, 7, 8)
        weights = [((0.51 + 0.45 * color) ** i) / (i + 1) for i in range(len(ratios))]
    else:
        color = settings["strike"]
        stretch = settings["inharmonic"]
        ratios = (1, 2.76 * stretch, 5.40 * stretch, 8.93 * stretch)
        weights = [1, 0.72 * color, 0.5 * color, 0.33 * color]

    stereo = np.zeros((len(t), 2))
    for i, (ratio, weight) in enumerate(zip(ratios, weights)):
        if hz * ratio >= rate / 2:
            continue
        phase = rng.uniform(-np.pi, np.pi)
        mode = weight * np.sin(2 * np.pi * hz * ratio * t + phase)
        if i:
            mode *= np.exp(decay * (i * 0.42))
        # Spread the overtones while keeping the root centered.
        spread = (-1) ** i * min(0.32, i * 0.12)
        stereo[:, 0] += mode * (1 - spread)
        stereo[:, 1] += mode * (1 + spread)
    if patch == "pluck":
        onset = t[: round(0.03 * rate)]
        noise = rng.standard_normal((len(onset), 2))
        stereo[: len(onset)] += (
            noise * ((0.035 + 0.08 * color) * np.exp(-onset / 0.004))[:, None]
        )
    return stereo


def sustained(
    patch: str, t: np.ndarray, hz: float, rate: int, settings: dict[str, float]
) -> np.ndarray:
    """Build the sustained voices around a stable, centered fundamental."""
    phase = 2 * np.pi * hz * t
    root = np.sin(phase)
    if patch == "sub":
        drive = settings["drive"]
        return np.column_stack(
            [np.tanh(root * (0.6 + drive * gain)) for gain in (1.4, 1.6)]
        )

    stereo = np.empty((len(t), 2))
    for channel, direction in enumerate((-1, 1)):
        ratio = 2 ** (direction * settings["detune_cents"] / 1200)
        voice = root + 0.45 * np.sin(phase * ratio + direction * 0.4)
        if hz * 2 * ratio < rate / 2:
            voice += settings["brightness"] * 0.4 * np.sin(2 * phase * ratio)
        stereo[:, channel] = voice
    return stereo
