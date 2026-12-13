"""T3a acceptance: degree to pitch resolution and note expansion."""

from __future__ import annotations

import copy

import music_fixtures as fx
import pytest

from tide.common import TideError
from tide.music.harmony import chord_at, resolve_pitch
from tide.music.notes import stem_notes

DM7 = {"tick": 0, "root_midi": 50, "intervals": [0, 3, 7, 10]}


@pytest.mark.parametrize(
    "degree,expected",
    [
        (0, 50),
        (1, 53),
        (3, 60),
        (4, 62),
        (5, 65),
        (8, 74),
        (-1, 48),
        (-4, 38),
        (-5, 36),
    ],
)
def test_degree_indexes_chord_intervals_with_octave_wrapping(degree, expected):
    assert resolve_pitch(DM7, degree) == expected


def test_transpose_adds_to_the_resolved_pitch():
    assert resolve_pitch(DM7, 2, 12) == 69 and resolve_pitch(DM7, 2, -7) == 50


def test_chord_at_picks_the_last_entry_at_or_before_the_tick():
    score = fx.base_score()
    assert chord_at(score, 0)["root_midi"] == 50
    assert chord_at(score, 4 * 3840 - 1)["root_midi"] == 50
    assert chord_at(score, 4 * 3840)["root_midi"] == 46
    assert chord_at(score, 12 * 3840)["root_midi"] == 52


def test_stem_notes_resolve_each_note_against_the_chord_at_its_own_tick():
    score = fx.base_score()
    score["stems"]["score"]["parts"] = [
        {"tick": 4 * 3840 - 1920, "motif": "theme", "instrument": "harp"}
    ]
    notes = stem_notes(score, "score")
    assert [n["tick"] for n in notes] == [
        4 * 3840 - 1920,
        4 * 3840 - 960,
        4 * 3840,
        4 * 3840 + 2400,
    ]
    assert [n["midi"] for n in notes] == [
        50,
        57,
        46 + 4,
        46 + 11,
    ]  # degrees 0,2 on Dm7; 1,3 on Bbmaj7
    assert [n["section"] for n in notes] == ["shore"] * 3 + ["shore"]
    assert (
        notes[0]["duration_frames"] == 30_000
        and notes[0]["frame"] == 4 * 120_000 - 60_000
    )


def test_same_motif_survives_reharmonization_with_identical_rhythm():
    score = fx.base_score()
    shore = [n for n in stem_notes(score, "score") if n["instrument"] == "harp"]
    first, third = (
        shore[:4],
        shore[8:12],
    )  # theme at tick 0 (Dm7) and tick 8 bars (Emaj7 root 52)
    assert [n["tick"] - first[0]["tick"] for n in first] == [
        n["tick"] - third[0]["tick"] for n in third
    ]
    assert [n["midi"] for n in first] != [n["midi"] for n in third]
    assert third[0]["section"] == "beyond"


def test_changing_harmony_changes_pitches_but_not_timing():
    score = fx.base_score()
    other = copy.deepcopy(score)
    other["harmony"][0]["root_midi"] = 52
    harp = lambda doc: [
        n for n in stem_notes(doc, "score") if n["instrument"] == "harp"
    ]
    a, b = harp(score), harp(other)
    assert [n["frame"] for n in a] == [n["frame"] for n in b]
    assert [n["midi"] + 2 for n in a[:4]] == [n["midi"] for n in b[:4]]


def test_instrument_swap_keeps_notes():
    score = fx.base_score()
    other = copy.deepcopy(score)
    other["instruments"]["harp"] = {"patch": "bronze"}
    strip = lambda notes: [
        {k: v for k, v in n.items() if k != "instrument"} for n in notes
    ]
    assert strip(stem_notes(score, "score")) == strip(stem_notes(other, "score"))


def test_unknown_stem_is_a_bad_reference():
    with pytest.raises(TideError) as exc:
        stem_notes(fx.base_score(), "nope")
    assert exc.value.code == "BAD_REFERENCE"
