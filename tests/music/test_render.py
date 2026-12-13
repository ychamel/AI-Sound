"""T3c acceptance: render_stem builds full-length aligned stems deterministically."""

from __future__ import annotations

import copy

import music_fixtures as fx
import numpy as np
import pytest
from music_fixtures import BAR, BAR_TICKS

from tide.common import TideError
from tide.music import render_stem, tick_to_frame

LENGTH = 12 * BAR


def render(score, stem, with_sources=True):
    return render_stem(score, stem, fx.read_source)


def onset(audio: np.ndarray, lo: int, hi: int, threshold: float = 0.02) -> int:
    window = np.abs(audio[lo:hi]).max(axis=1)
    return lo + int(np.argmax(window > threshold * window.max()))


def test_every_stem_is_full_length_stereo_float32_and_aligned():
    score = fx.with_sampler_and_performance(fx.base_score())
    for stem in score["stems"]:
        audio = render(score, stem)
        assert (
            audio.shape
            == (tick_to_frame(score, score["length_ticks"]), 2)
            == (LENGTH, 2)
        )
        assert (
            audio.dtype == np.float32
            and np.isfinite(audio).all()
            and np.abs(audio).max() > 0.01
        )


def test_rendering_twice_gives_identical_bytes():
    score = fx.base_score()
    assert render(score, "score").tobytes() == render(score, "score").tobytes()


def test_a_stem_does_not_depend_on_other_stems_or_unused_parts_of_the_score():
    score = fx.base_score()
    other = copy.deepcopy(score)
    other["stems"]["crest"]["parts"] = []
    other["stems"]["pulse"]["parts"][0]["gain_db"] = -20
    other["instruments"]["bronze"] = {"patch": "bronze", "settings": {"decay_s": 1.0}}
    other["motifs"]["unused"] = {
        "ticks": 960,
        "notes": [
            {
                "tick": 0,
                "duration_ticks": 960,
                "degree": 0,
                "velocity": 1,
                "articulation": "normal",
            }
        ],
    }
    assert render(score, "score").tobytes() == render(other, "score").tobytes()
    assert render(score, "pulse").tobytes() != render(other, "pulse").tobytes()


def test_stem_gain_db_is_not_applied_but_placement_gain_is():
    score = fx.base_score()
    other = copy.deepcopy(score)
    other["stems"]["pulse"]["gain_db"] = -30
    assert render(score, "pulse").tobytes() == render(other, "pulse").tobytes()
    quiet = copy.deepcopy(score)
    for part in quiet["stems"]["pulse"]["parts"]:
        part["gain_db"] = -6.0
    ratio = np.abs(render(quiet, "pulse")).max() / np.abs(render(score, "pulse")).max()
    assert ratio == pytest.approx(10 ** (-6 / 20), rel=0.02)


def test_adding_a_note_leaves_earlier_audio_untouched():
    score = fx.base_score()
    other = copy.deepcopy(score)
    other["stems"]["score"]["parts"].append(
        {"tick": 5 * BAR_TICKS, "motif": "theme", "instrument": "harp"}
    )
    cut = tick_to_frame(score, 5 * BAR_TICKS)
    assert np.array_equal(render(score, "score")[:cut], render(other, "score")[:cut])
    assert not np.array_equal(
        render(score, "score")[cut : cut + 30_000],
        render(other, "score")[cut : cut + 30_000],
    )


def single_note_score(patch: str, root: int = 57, settings=None) -> dict:
    score = fx.base_score()
    score["harmony"] = [{"tick": 0, "root_midi": root, "intervals": [0, 3, 7, 10]}]
    score["instruments"] = {"inst": {"patch": patch, "settings": settings or {}}}
    score["motifs"] = {
        "one": {
            "ticks": BAR_TICKS,
            "notes": [
                {
                    "tick": 960,
                    "duration_ticks": 1920,
                    "degree": 0,
                    "velocity": 0.8,
                    "articulation": "normal",
                }
            ],
        }
    }
    score["stems"] = {
        "score": {
            "bus": "music",
            "min_level": 0,
            "gain_db": 0,
            "parts": [{"tick": 0, "motif": "one", "instrument": "inst"}],
            "performances": [],
        }
    }
    return score


def fundamental(audio: np.ndarray, start: int) -> float:
    seg = audio[start : start + 48_000, 0]
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
    freqs = np.fft.rfftfreq(len(seg), 1 / 48_000)
    band = (freqs > 50) & (freqs < 1000)
    return float(freqs[band][np.argmax(spec[band])])


def test_reharmonizing_moves_the_pitch_and_keeps_the_timing():
    a = render(single_note_score("sub", 57), "score")
    b = render(single_note_score("sub", 59), "score")
    start = tick_to_frame(fx.base_score(), 960)
    assert (
        abs(fundamental(a, start) - 220.0) < 1.5
        and abs(fundamental(b, start) - 246.94) < 1.5
    )
    assert abs(onset(a, 0, 120_000) - onset(b, 0, 120_000)) <= 48


@pytest.mark.parametrize("patch", ["pluck", "bronze", "sub"])
def test_swapping_the_instrument_keeps_the_onset_on_the_grid(patch):
    audio = render(single_note_score(patch), "score")
    assert abs(onset(audio, 0, 120_000) - fx.BEAT) <= 240  # within 5 ms of beat two


def test_performance_lands_exactly_on_its_tick_after_the_native_rate_conversion():
    score = fx.with_sampler_and_performance(fx.base_score())
    score["stems"]["crest"]["parts"] = []
    audio = render(score, "crest")
    start = tick_to_frame(score, 3 * BAR_TICKS)
    peak = int(np.argmax(np.abs(audio[:, 0])))
    assert (
        abs(peak - (start + 5000)) <= 1
    )  # native frame 10000 at 96 kHz is delivery frame 5000
    assert np.abs(audio[:, 0]).max() == pytest.approx(0.8 * 10 ** (-6 / 20), rel=0.05)
    assert not audio[: start - 100].any() and not audio[start + 6000 :].any()


@pytest.mark.parametrize(
    "end_native,frames", [(1000, 1088), (1050, 1143), (44_100, 48_000)]
)
def test_44k_performance_length_is_the_exact_ratio_rounded_to_the_nearest_frame(
    end_native, frames
):
    score = fx.base_score()
    score["stems"]["crest"]["parts"] = []
    score["stems"]["crest"]["performances"] = [
        {
            "source_id": fx.SID_44K,
            "start_native": 0,
            "end_native": end_native,
            "tick": 3 * BAR_TICKS,
            "gain_db": 0,
        }
    ]
    audio = render(score, "crest")
    start = tick_to_frame(score, 3 * BAR_TICKS)
    assert (
        audio[start + frames - 1, 0] != 0
        and audio[start + frames, 0] == 0
        and not audio[:start].any()
    )
    assert audio[start + frames // 2, 0] == pytest.approx(0.5, abs=0.01)


def looped_pair(patch_decay: float = 3.0):
    """Same single note rendered in a looping 4-bar section and in an 8-bar reference where its tail is intact."""

    def mk(bars: int, loop: bool) -> dict:
        score = single_note_score("pluck", settings={"decay_s": patch_decay})
        score["length_ticks"] = bars * BAR_TICKS
        score["sections"] = [
            {"id": "shore", "start_tick": 0, "end_tick": bars * BAR_TICKS, "loop": loop}
        ]
        score["transitions"] = []
        score["stems"]["score"]["parts"] = [
            {"tick": 3 * BAR_TICKS + 1920, "motif": "one", "instrument": "inst"}
        ]
        score["motifs"]["one"]["notes"][0]["tick"] = 0
        score["motifs"]["one"]["ticks"] = BAR_TICKS // 2
        score["motifs"]["one"]["notes"][0]["duration_ticks"] = 960
        return score

    return mk(4, True), mk(4, False), mk(8, False)


def test_a_looping_section_folds_the_tail_that_passes_its_end_back_to_its_start():
    looped, _, reference = looped_pair()
    L = 4 * BAR
    ref = render(reference, "score").astype(np.float64)
    want = ref[:L] + ref[L : 2 * L]
    got = render(looped, "score").astype(np.float64)
    assert np.abs(ref[L : 2 * L]).max() > 0.01  # the note really rings past the end
    assert np.abs(got - want).max() < 1e-5


def test_a_non_looping_section_ends_the_tail_with_a_short_linear_fade():
    _, once, reference = looped_pair()
    L = 4 * BAR
    ref = render(reference, "score").astype(np.float64)[:L]
    got = render(once, "score").astype(np.float64)
    assert np.array_equal(got[: L - 480], ref[: L - 480])
    ramp = (L - 1 - np.arange(L - 480, L)) / 479.0
    assert np.abs(got[L - 480 :] - ref[L - 480 :] * ramp[:, None]).max() < 1e-6
    assert got[L - 1].tolist() == [0.0, 0.0]


def test_section_tails_never_leak_into_the_next_section():
    score = fx.base_score()
    with_note = copy.deepcopy(score)
    with_note["stems"]["score"]["parts"].append(
        {"tick": 8 * BAR_TICKS - 960, "motif": "unused_hold", "instrument": "harp"}
    )
    with_note["motifs"]["unused_hold"] = {
        "ticks": 1920,
        "notes": [
            {
                "tick": 0,
                "duration_ticks": 960,
                "degree": 0,
                "velocity": 1,
                "articulation": "normal",
            }
        ],
    }
    start = 8 * BAR
    assert np.array_equal(
        render(score, "score")[start:], render(with_note, "score")[start:]
    )


def test_render_errors_are_typed():
    score = fx.base_score()
    with pytest.raises(TideError) as exc:
        render(score, "nope")
    assert exc.value.code == "BAD_REFERENCE"
    with pytest.raises(TideError) as exc:
        render_stem(
            fx.with_sampler_and_performance(score),
            "crest",
            lambda sid: (_ for _ in ()).throw(
                TideError("MISSING_SOURCE", sid, "gone", "restore it")
            ),
        )
    assert exc.value.code == "MISSING_SOURCE"
