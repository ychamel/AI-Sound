"""Render one stem of a score to the full-length common 48 kHz stereo buffer."""

from __future__ import annotations

from typing import Any, Callable

import numpy as np

Doc = dict[str, Any]
Audio = np.ndarray
Native = tuple[int, np.ndarray]


def render_stem(score: Doc, stem_id: str, read_source: Callable[[str], Native]) -> Audio:
    """(tick_to_frame(length_ticks), 2) float32; stem gain_db is NOT applied."""
    raise NotImplementedError
