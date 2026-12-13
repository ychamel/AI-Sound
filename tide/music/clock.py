"""Musical tick to frame conversion and beat/bar grid calculation."""

from __future__ import annotations

import math
from fractions import Fraction
from typing import Any

from tide.common import PPQ, TideError

Doc = dict[str, Any]


def _score_path(score: Doc, pointer: str) -> str:
    return f"score:{score.get('id', '?')}#{pointer}"


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def tick_to_frame(score: Doc, tick: int, *, rate: int = 48_000) -> int:
    """Frame of an absolute tick: exact rational sum over tempo segments, rounded once, ties up."""
    if not _is_int(tick) or tick < 0:
        raise TideError(
            "INVALID_INPUT",
            _score_path(score, "/tick"),
            "tick must be a non-negative integer",
            "Use an integer tick greater than or equal to zero.",
        )
    if not _is_int(rate) or rate <= 0:
        raise TideError(
            "INVALID_INPUT",
            _score_path(score, "/rate"),
            "rate must be a positive integer",
            "Use a positive sample rate in frames per second.",
        )

    tempo = score.get("tempo", [])
    segments = sorted(tempo, key=lambda segment: segment["tick"])
    total = Fraction(0)
    for index, segment in enumerate(segments):
        start = segment["tick"]
        if start >= tick:
            break
        stop = tick
        if index + 1 < len(segments):
            stop = min(stop, segments[index + 1]["tick"])
        if stop <= start:
            continue
        try:
            bpm = Fraction(str(segment["bpm"]))
        except (TypeError, ValueError, ZeroDivisionError) as exc:
            raise TideError(
                "INVALID_DOCUMENT",
                _score_path(score, "/tempo"),
                "tempo must be a finite positive BPM value",
                "Set every tempo segment to a positive BPM value.",
            ) from exc
        if bpm <= 0:
            raise TideError(
                "INVALID_DOCUMENT",
                _score_path(score, "/tempo"),
                "tempo must be greater than zero",
                "Set every tempo segment to a positive BPM value.",
            )
        total += Fraction(stop - start) * rate * 60 / (PPQ * bpm)

    return math.floor(total + Fraction(1, 2))


def beat_ticks(score: Doc) -> int:
    """Ticks per beat for the score meter (960 * 4 / denominator)."""
    meter = score.get("meter")
    if not isinstance(meter, (list, tuple)) or len(meter) != 2:
        raise TideError(
            "INVALID_DOCUMENT",
            _score_path(score, "/meter"),
            "meter must contain a numerator and denominator",
            "Set meter to two positive integers such as [4, 4].",
        )
    numerator, denominator = meter
    if (
        not _is_int(numerator)
        or numerator <= 0
        or not _is_int(denominator)
        or denominator <= 0
        or denominator & (denominator - 1) != 0
        or (PPQ * 4) % denominator != 0
    ):
        raise TideError(
            "INVALID_DOCUMENT",
            _score_path(score, "/meter"),
            "meter denominator must be a positive power of two that divides 3840",
            "Use a valid time signature such as [4, 4] or [6, 8].",
        )
    return PPQ * 4 // denominator


def bar_ticks(score: Doc) -> int:
    """Ticks per bar (beats per bar * ticks per beat)."""
    return score["meter"][0] * beat_ticks(score)


def grid_ticks(score: Doc, unit: str) -> list[int]:
    """Ticks of every `beat` or `bar` boundary from zero through length_ticks inclusive."""
    if unit == "beat":
        step = beat_ticks(score)
    elif unit == "bar":
        step = bar_ticks(score)
    else:
        raise TideError(
            "INVALID_INPUT",
            _score_path(score, "/grid"),
            "grid unit must be 'beat' or 'bar'",
            "Choose either 'beat' or 'bar'.",
        )

    length = score.get("length_ticks")
    if not _is_int(length) or length < 0:
        raise TideError(
            "INVALID_DOCUMENT",
            _score_path(score, "/length_ticks"),
            "length_ticks must be a non-negative integer",
            "Set the score length in non-negative ticks.",
        )
    return list(range(0, length + 1, step))
