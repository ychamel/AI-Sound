"""Chord lookup and scale-degree to MIDI pitch resolution."""

from __future__ import annotations

from typing import Any

from tide.common import TideError

Doc = dict[str, Any]


def _score_path(score: Doc, pointer: str) -> str:
    return f"score:{score.get('id', '?')}#{pointer}"


def chord_at(score: Doc, tick: int) -> Doc:
    """The last harmony entry with entry.tick <= tick."""
    chord = None
    for entry in score.get("harmony", []):
        if entry["tick"] <= tick:
            chord = entry
    if chord is None:
        raise TideError(
            "INVALID_DOCUMENT",
            _score_path(score, "/harmony"),
            f"no harmony entry is active at tick {tick}",
            "Add a harmony entry at or before this tick.",
        )
    return chord


def resolve_pitch(chord: Doc, degree: int, transpose_st: int = 0) -> int:
    """root + intervals[degree mod n] + 12 * (degree // n, floored) + transpose (MIDI note number)."""
    intervals = chord.get("intervals")
    if not isinstance(intervals, (list, tuple)) or not intervals:
        raise TideError(
            "INVALID_INPUT",
            "chord#/intervals",
            "chord intervals must be a non-empty sequence",
            "Provide at least one chord interval in semitones.",
        )
    if not isinstance(degree, int) or isinstance(degree, bool):
        raise TideError(
            "INVALID_INPUT",
            "chord#/degree",
            "degree must be an integer",
            "Use an integer scale degree.",
        )
    if not isinstance(transpose_st, int) or isinstance(transpose_st, bool):
        raise TideError(
            "INVALID_INPUT",
            "chord#/transpose_st",
            "transpose_st must be an integer",
            "Use an integer number of semitones.",
        )
    root = chord.get("root_midi")
    if not isinstance(root, int) or isinstance(root, bool):
        raise TideError(
            "INVALID_INPUT",
            "chord#/root_midi",
            "root_midi must be an integer",
            "Use an integer MIDI note number for the chord root.",
        )
    if any(
        not isinstance(interval, int) or isinstance(interval, bool)
        for interval in intervals
    ):
        raise TideError(
            "INVALID_INPUT",
            "chord#/intervals",
            "chord intervals must be integers",
            "Use integer semitone offsets.",
        )

    count = len(intervals)
    return root + intervals[degree % count] + 12 * (degree // count) + transpose_st
