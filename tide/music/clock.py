"""One musical clock: ticks (960 PPQ) to 48 kHz frames through the tempo map, plus beat/bar grids."""

from __future__ import annotations

from typing import Any

Doc = dict[str, Any]


def tick_to_frame(score: Doc, tick: int, *, rate: int = 48_000) -> int:
    """Frame of an absolute tick: exact rational sum over tempo segments, rounded once, ties up."""
    raise NotImplementedError


def beat_ticks(score: Doc) -> int:
    """Ticks per beat for the score meter (960 * 4 / denominator)."""
    raise NotImplementedError


def bar_ticks(score: Doc) -> int:
    """Ticks per bar (beats per bar * ticks per beat)."""
    raise NotImplementedError


def grid_ticks(score: Doc, unit: str) -> list[int]:
    """Ticks of every `beat` or `bar` boundary from zero through length_ticks inclusive."""
    raise NotImplementedError
