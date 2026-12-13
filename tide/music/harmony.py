"""Harmony: the chord active at a tick and motif degree to MIDI pitch."""

from __future__ import annotations

from typing import Any

Doc = dict[str, Any]


def chord_at(score: Doc, tick: int) -> Doc:
    """The last harmony entry with entry.tick <= tick."""
    raise NotImplementedError


def resolve_pitch(chord: Doc, degree: int, transpose_st: int = 0) -> int:
    """root + intervals[degree mod n] + 12 * (degree // n, floored) + transpose (MIDI note number)."""
    raise NotImplementedError
