"""Cheap deterministic spectral descriptors for similarity (mono mix, native rate)."""

from __future__ import annotations

import numpy as np


def describe(rate: int, audio: np.ndarray) -> list[float]:
    """Fixed-length vector: RMS dB, crest, log spectral centroid, rolloff, flatness, zero-crossing rate, 6 octave-band energies (rate-normalised)."""
    raise NotImplementedError


def distance(a: list[float], b: list[float]) -> float:
    """Euclidean distance on standardised descriptors, 0 for identical."""
    raise NotImplementedError
