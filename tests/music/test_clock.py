"""T1 acceptance: the one musical clock (tick to frame, beat and bar grids)."""

from __future__ import annotations

import copy
import math
from fractions import Fraction

import pytest
from music_fixtures import BAR, BAR_TICKS, BEAT, base_score

from tide.common import TideError
from tide.music import tick_to_frame
from tide.music.clock import bar_ticks, beat_ticks, grid_ticks


def reference_frame(tempo: list[dict], tick: int) -> int:
    """Independent exact-rational reference: sum unrounded segment durations, round once, ties up."""
    total = Fraction(0)
    for i, seg in enumerate(tempo):
        end = tempo[i + 1]["tick"] if i + 1 < len(tempo) else None
        stop = tick if end is None else min(tick, end)
        if stop > seg["tick"]:
            total += (
                Fraction(stop - seg["tick"])
                * 48000
                * 60
                / (960 * Fraction(str(seg["bpm"])))
            )
    return math.floor(total + Fraction(1, 2))


def with_tempo(tempo: list[dict]) -> dict:
    score = copy.deepcopy(base_score())
    score["tempo"] = tempo
    return score


def test_96_bpm_is_31_and_a_quarter_frames_per_tick():
    score = base_score()
    assert tick_to_frame(score, 0) == 0
    assert tick_to_frame(score, 960) == BEAT
    assert tick_to_frame(score, BAR_TICKS) == BAR
    assert tick_to_frame(score, 12 * BAR_TICKS) == 12 * BAR


def test_rounding_happens_once_on_the_absolute_position_ties_up():
    score = with_tempo([{"tick": 0, "bpm": 90}])
    assert [tick_to_frame(score, t) for t in (1, 2, 3)] == [
        33,
        67,
        100,
    ]  # repeated rounding would give 66 at tick 2
    score = with_tempo([{"tick": 0, "bpm": 128}])
    assert tick_to_frame(score, 24) == 563  # 562.5 rounds up, not to even


def test_tempo_changes_integrate_segments():
    score = with_tempo([{"tick": 0, "bpm": 120}, {"tick": 960, "bpm": 60}])
    assert tick_to_frame(score, 960) == 24000
    assert tick_to_frame(score, 1920) == 72000


def test_decimal_bpm_is_exact_rational_from_its_spelling():
    tempo = [
        {"tick": 0, "bpm": 133.3},
        {"tick": 1000, "bpm": 71.7},
        {"tick": 5001, "bpm": 90},
    ]
    score = with_tempo(tempo)
    for tick in (1, 999, 1000, 1001, 4321, 5001, 7777, 46080):
        assert tick_to_frame(score, tick) == reference_frame(tempo, tick)


@pytest.mark.parametrize("bad", [-1, 1.5, "3", True])
def test_bad_tick_is_an_error(bad):
    with pytest.raises(TideError) as exc:
        tick_to_frame(base_score(), bad)
    assert exc.value.code == "INVALID_INPUT"


def test_grid_ticks_include_zero_and_the_end_boundary():
    score = base_score()
    assert beat_ticks(score) == 960 and bar_ticks(score) == BAR_TICKS
    bars = grid_ticks(score, "bar")
    assert bars[0] == 0 and bars[-1] == 12 * BAR_TICKS and len(bars) == 13
    beats = grid_ticks(score, "beat")
    assert len(beats) == 49 and beats[1] == 960


@pytest.mark.parametrize(
    "meter,beat,bar",
    [
        ([3, 4], 960, 2880),
        ([6, 8], 480, 2880),
        ([7, 8], 480, 3360),
        ([2, 2], 1920, 3840),
    ],
)
def test_meters(meter, beat, bar):
    score = base_score()
    score["meter"] = meter
    assert (beat_ticks(score), bar_ticks(score)) == (beat, bar)


def test_non_power_of_two_denominator_is_rejected():
    score = base_score()
    score["meter"] = [4, 3]
    with pytest.raises(TideError) as exc:
        beat_ticks(score)
    assert exc.value.code == "INVALID_DOCUMENT" and "/meter" in exc.value.path


def test_native_rate_conversion_for_baking():
    score = base_score()
    assert tick_to_frame(score, 960, rate=96000) == 2 * BEAT
