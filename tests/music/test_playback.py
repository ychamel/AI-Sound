"""T4 acceptance: level gating, section crossfades and the shared transport (no restart)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from music_fixtures import (
    BAR,
    INITIAL,
    decision,
    hand_music,
    level_action,
)

from tide.common import TideError
from tide.music import music_layers, schedule, state_at

STEM_FRAMES = 12 * BAR


def stems() -> dict[str, np.ndarray]:
    """Each stem is a distinct ramp so a sample identifies its stem and transport position exactly."""
    ramp = np.arange(STEM_FRAMES, dtype=np.float64) / STEM_FRAMES
    return {
        "score": np.stack([ramp, ramp], 1).astype(np.float32),
        "pulse": np.stack([ramp + 1, ramp + 1], 1).astype(np.float32),
        "crest": np.stack([ramp + 2, ramp + 2], 1).astype(np.float32),
    }


def layers(decisions, frames=8 * BAR, music=None):
    return music_layers(music or hand_music(), stems(), INITIAL, decisions, frames)


FADE = 2400
PULSE_ON = [decision("level", 330_240, 360_000, 1, "applied", 360_000, FADE)]


def test_layers_have_one_array_per_stem_with_the_scene_length():
    out = layers([])
    assert set(out) == {"score", "pulse", "crest"}
    assert all(a.shape == (8 * BAR, 2) and a.dtype == np.float32 for a in out.values())


def test_level_zero_plays_only_the_base_stem_and_silences_the_rest_exactly():
    out = layers([])
    assert np.array_equal(out["score"], stems()["score"][: 8 * BAR])
    assert not out["pulse"].any() and not out["crest"].any()


def test_pulse_fades_in_linearly_from_the_resolved_bar_and_the_score_stem_never_restarts():
    out = layers(PULSE_ON)
    s = stems()
    assert not out["pulse"][:360_000].any()
    assert out["pulse"][360_000, 0] == 0.0
    assert out["pulse"][361_200, 0] == pytest.approx(
        0.5 * s["pulse"][361_200, 0], abs=1e-6
    )
    assert np.array_equal(out["pulse"][362_400:], s["pulse"][362_400 : 8 * BAR])
    assert np.array_equal(
        out["score"], s["score"][: 8 * BAR]
    )  # same transport, no restart at the boundary


def test_pulse_release_fades_out_and_stays_silent():
    rows = PULSE_ON + [decision("level", 700_800, 720_000, 0, "applied", 720_000, FADE)]
    out = layers(rows)
    s = stems()
    assert np.array_equal(out["pulse"][362_400:720_000], s["pulse"][362_400:720_000])
    assert out["pulse"][721_200, 0] == pytest.approx(
        0.5 * s["pulse"][721_200, 0], abs=1e-6
    )
    assert not out["pulse"][722_400:].any()


def test_a_reversal_mid_fade_ramps_from_the_current_gain():
    rows = [
        decision("level", 0, 360_000, 1, "applied", 360_000, FADE),
        decision("level", 361_000, 361_200, 0, "applied", 361_200, FADE),
    ]
    out = layers(rows)
    s = stems()
    assert out["pulse"][362_400, 0] == pytest.approx(
        0.25 * s["pulse"][362_400, 0], abs=1e-6
    )
    assert not out["pulse"][363_600:].any()


def test_cancelled_and_pending_decisions_change_nothing():
    rows = [
        decision("level", 330_240, 360_000, 1, "cancelled", 350_000, FADE),
        decision("level", 900_000, 960_000, 2, "pending", None, FADE),
    ]
    assert not layers(rows)["pulse"].any()


def test_level_two_opens_crest_and_zero_fade_is_a_hard_switch():
    out = layers([decision("level", 0, 120_000, 2, "applied", 120_000, 0)])
    s = stems()
    assert not out["crest"][:120_000].any() and not out["pulse"][:120_000].any()
    assert np.array_equal(out["crest"][120_000:], s["crest"][120_000 : 8 * BAR])
    assert np.array_equal(out["pulse"][120_000:], s["pulse"][120_000 : 8 * BAR])


def test_section_change_crossfades_equal_power_between_old_and_new_positions():
    rows = [
        decision(
            "section", 100_000, 120_000, "beyond", "applied", 120_000, 24_000, "arrival"
        )
    ]
    frames = 8 * BAR
    out = layers(rows, frames)["score"][:, 0]
    s = stems()["score"][:, 0]
    assert np.array_equal(out[:120_000], s[:120_000])
    for t in (120_000, 126_000, 132_000, 143_999):
        u = (t - 120_000) / 24_000
        want = s[t] * math.cos(math.pi / 2 * u) + s[8 * BAR + (t - 120_000)] * math.sin(
            math.pi / 2 * u
        )
        assert out[t] == pytest.approx(want, abs=2e-6), t
    expect = np.array(
        [s[8 * BAR + ((t - 120_000) % (4 * BAR))] for t in range(144_000, frames, 997)],
        np.float32,
    )
    assert np.array_equal(
        out[144_000:frames:997], expect
    )  # loops inside beyond, sample-exact


def test_the_outgoing_section_keeps_looping_during_the_fade():
    rows = [
        decision(
            "section", 0, 8 * BAR - 1_000, "beyond", "applied", 8 * BAR - 1_000, 24_000
        )
    ]
    out = layers(rows, 8 * BAR + 24_000)["score"][:, 0]
    s = stems()["score"][:, 0]
    t = 8 * BAR + 5_000  # shore wrapped to its start, beyond 6000 frames in
    u = (t - (8 * BAR - 1_000)) / 24_000
    want = s[5_000] * math.cos(math.pi / 2 * u) + s[
        8 * BAR + (t - (8 * BAR - 1_000))
    ] * math.sin(math.pi / 2 * u)
    assert out[t] == pytest.approx(want, abs=2e-6)


def test_levels_and_sections_compose_and_the_pulse_stays_gated_through_a_crossfade():
    rows = PULSE_ON + [
        decision("section", 100_000, 480_000, "beyond", "applied", 480_000, 24_000)
    ]
    out = layers(rows, 8 * BAR)
    assert not out["pulse"][:360_000].any() and out["pulse"][400_000:480_000].any()
    assert not out["crest"].any()


def test_state_at_reads_applied_decisions_only():
    rows = PULSE_ON + [
        decision("section", 700_000, 720_000, "beyond", "applied", 720_000, 24_000),
        decision("level", 800_000, 840_000, 0, "pending", None, FADE),
    ]
    assert state_at(hand_music(), INITIAL, rows, 359_999) == {
        "section": "shore",
        "level": 0,
        "score_frame": 359_999,
    }
    assert state_at(hand_music(), INITIAL, rows, 360_000)["level"] == 1
    assert state_at(hand_music(), INITIAL, rows, 730_000) == {
        "section": "beyond",
        "level": 1,
        "score_frame": 8 * BAR + 10_000,
    }
    assert state_at(hand_music(), INITIAL, rows, 1_000_000)["level"] == 1


def test_end_to_end_with_schedule_matches_the_fixed_proof():
    rows = schedule(
        hand_music(),
        INITIAL,
        [level_action(330_240, 1), level_action(700_800, 0)],
        8 * BAR,
    )
    out = layers(rows)
    assert (
        not out["pulse"][:360_000].any()
        and out["pulse"][362_400:720_000].any()
        and not out["pulse"][722_400:].any()
    )
    assert not out["crest"].any()


def test_stem_buffers_must_match_the_score_length_and_all_stems_present():
    bad = stems()
    bad["pulse"] = bad["pulse"][:-1]
    with pytest.raises(TideError) as exc:
        music_layers(hand_music(), bad, INITIAL, [], 1000)
    assert exc.value.code == "INVALID_INPUT" and "pulse" in exc.value.message
    missing = stems()
    del missing["crest"]
    with pytest.raises(TideError):
        music_layers(hand_music(), missing, INITIAL, [], 1000)


def test_a_non_looping_section_is_silent_after_its_end_and_never_reads_the_next():
    music = hand_music(beyond_loop=False)
    rows = [decision("section", 0, 120_000, "beyond", "applied", 120_000, 0)]
    out = music_layers(music, stems(), INITIAL, rows, 8 * BAR)["score"][:, 0]
    s = stems()["score"][:, 0]
    end = 120_000 + 4 * BAR
    assert out[end - 1] == s[12 * BAR - 1]
    assert not out[end:].any()
    assert (
        state_at(music, INITIAL, rows, end + 10)["score_frame"] == 12 * BAR
    )  # position reported capped at the end


def test_a_non_looping_voice_fading_out_is_silent_after_its_own_end():
    music = hand_music(beyond_loop=False)
    rows = [
        decision("section", 0, 120_000, "beyond", "applied", 120_000, 0),
        decision(
            "section",
            0,
            120_000 + 4 * BAR - 1_000,
            "shore",
            "applied",
            120_000 + 4 * BAR - 1_000,
            24_000,
        ),
    ]
    out = music_layers(music, stems(), INITIAL, rows, 8 * BAR)["score"][:, 0]
    t = (
        120_000 + 4 * BAR + 2_000
    )  # beyond ended 1 000 frames ago, shore fading in 3 000 frames
    s = stems()["score"][:, 0]
    u = 3_000 / 24_000
    assert out[t] == pytest.approx(
        s[(t - (120_000 + 4 * BAR - 1_000)) % (8 * BAR)] * math.sin(math.pi / 2 * u),
        abs=2e-6,
    )
