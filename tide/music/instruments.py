"""Deterministic patches (pluck, pad, bronze, sub, sampler) rendering one note to a stereo array."""

from __future__ import annotations

from typing import Any

import numpy as np

Doc = dict[str, Any]


def validate_instrument(name: str, instrument: Doc, records: dict[str, Doc]) -> None:
    """TideError for an unknown patch, unknown/invalid setting, or missing sampler source/root."""
    raise NotImplementedError


def render_note(instrument: Doc, *, midi: int, velocity: float, duration_frames: int, articulation: str,
                seed: int, read_source=None, rate: int = 48_000) -> np.ndarray:
    """(duration + release tail, 2) float32, peak <= 1. Same arguments give identical bytes."""
    raise NotImplementedError
