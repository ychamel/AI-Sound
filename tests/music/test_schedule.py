"""T4 acceptance: bar-quantized requests, supersede, cancel, pending, ordering (trace.v1 rules)."""

from __future__ import annotations

import copy

import pytest
from music_fixtures import (
    BAR,
    INITIAL,
    cancel_action,
    decision,
    hand_music,
    level_action,
    section_action,
)

from tide.common import TideError
from tide.music import schedule

FRAMES = 8 * BAR  # the fixed replay length: 960000


def run(actions, music=None, frames=FRAMES):
    return schedule(music or hand_music(), INITIAL, actions, frames)


def test_fixed_proof_pulse_enters_on_bar_four_and_releases_on_bar_seven():
    rows = run([level_action(330_240, 1), level_action(700_800, 0)])
    assert rows == [
        decision("level", 330_240, 360_000, 1, "applied", 360_000, 2400),
        decision("level", 700_800, 720_000, 0, "applied", 720_000, 2400),
    ]


def test_retreat_before_the_boundary_cancels_the_pending_level():
    rows = run([level_action(330_240, 1), level_action(350_000, 0)])
    assert rows == [decision("level", 330_240, 360_000, 1, "cancelled", 350_000, 2400)]


def test_cancel_action_clears_pending_and_a_cancel_with_nothing_pending_is_ignored():
    rows = run(
        [
            cancel_action(100, "level"),
            level_action(330_240, 1),
            cancel_action(340_000, "level"),
        ]
    )
    assert rows == [decision("level", 330_240, 360_000, 1, "cancelled", 340_000, 2400)]


def test_request_on_an_exact_boundary_applies_immediately_and_a_late_one_waits_for_the_next():
    assert run([level_action(360_000, 1)]) == [
        decision("level", 360_000, 360_000, 1, "applied", 360_000, 2400)
    ]
    assert run([level_action(360_001, 1)]) == [
        decision("level", 360_001, 480_000, 1, "applied", 480_000, 2400)
    ]


def test_beat_and_now_quantization():
    assert run([level_action(300_001, 1)], hand_music(level_quantize="beat")) == [
        decision("level", 300_001, 330_000, 1, "applied", 330_000, 2400)
    ]
    assert run([level_action(300_001, 1)], hand_music(level_quantize="now")) == [
        decision("level", 300_001, 300_001, 1, "applied", 300_001, 2400)
    ]


def test_new_target_supersedes_pending_work_and_rows_stay_in_request_order():
    rows = run([level_action(100_000, 1), level_action(110_000, 2)])
    assert rows == [
        decision("level", 100_000, 120_000, 1, "cancelled", 110_000, 2400),
        decision("level", 110_000, 120_000, 2, "applied", 120_000, 2400),
    ]


def test_requesting_the_current_value_is_ignored_when_idle():
    assert run([level_action(1_000, 0)]) == []
    assert (
        run([level_action(100_000, 1), level_action(130_000, 1)])[0]["status"]
        == "applied"
    )
    assert (
        len(run([level_action(100_000, 1), level_action(130_000, 1)])) == 1
    )  # redundant, no new row


def test_request_due_at_or_after_the_end_stays_pending_without_resolved_frame():
    rows = run([level_action(900_000, 1)])
    assert rows == [decision("level", 900_000, 960_000, 1, "pending", None, 2400)]
    assert "resolved_frame" not in rows[0]
    assert run([level_action(959_999, 1)])[0]["status"] == "pending"
    assert run([level_action(960_000 - 120_000, 1)])[0]["status"] == "applied"


def test_pending_work_applies_before_later_input_at_the_same_frame_and_that_boundary_is_spent():
    rows = run([level_action(330_240, 1), level_action(360_000, 0)])
    assert rows == [
        decision("level", 330_240, 360_000, 1, "applied", 360_000, 2400),
        decision("level", 360_000, 480_000, 0, "applied", 480_000, 2400),
    ]


def test_section_change_uses_the_transition_quantize_fade_and_stinger():
    rows = run([section_action(100_000, "beyond")], frames=2 * FRAMES)
    assert rows == [
        decision(
            "section", 100_000, 120_000, "beyond", "applied", 120_000, 24_000, "arrival"
        )
    ]
    back = run(
        [section_action(100_000, "beyond"), section_action(700_000, "shore")],
        frames=2 * FRAMES,
    )
    assert back[1] == decision(
        "section", 700_000, 720_000, "shore", "applied", 720_000, 24_000
    )


def test_one_pending_request_each_for_level_and_section_and_they_apply_together():
    rows = run([level_action(100_000, 1), section_action(105_000, "beyond")])
    assert [(r["kind"], r["due_frame"], r["status"]) for r in rows] == [
        ("level", 120_000, "applied"),
        ("section", 120_000, "applied"),
    ]


def test_cancelling_a_section_leaves_the_level_alone():
    rows = run(
        [
            level_action(100_000, 1),
            section_action(105_000, "beyond"),
            cancel_action(110_000, "section"),
        ]
    )
    assert [(r["kind"], r["status"]) for r in rows] == [
        ("level", "applied"),
        ("section", "cancelled"),
    ]
    assert rows[1]["resolved_frame"] == 110_000 and rows[1]["due_frame"] == 120_000


def test_section_to_the_current_section_is_ignored_and_unknown_section_is_an_error():
    assert run([section_action(100, "shore")]) == []
    with pytest.raises(TideError) as exc:
        run([section_action(100, "nowhere")])
    assert exc.value.code == "BAD_REFERENCE" and "nowhere" in exc.value.message


def test_a_pending_level_is_recomputed_in_the_new_section_strictly_after_the_spent_entry_boundary():
    music = hand_music(shore_to_beyond="now")
    rows = schedule(
        music,
        INITIAL,
        [level_action(90_000, 1), section_action(100_000, "beyond")],
        2 * FRAMES,
    )
    assert rows[0] == decision("level", 90_000, 220_000, 1, "applied", 220_000, 2400)
    assert rows[1] == decision(
        "section", 100_000, 100_000, "beyond", "applied", 100_000, 24_000, "arrival"
    )


def test_looping_section_includes_its_end_as_a_boundary_and_wraps():
    # beyond is 4 bars long and loops: one frame before the wrap the next boundary is its end, then it wraps
    music = hand_music(shore_to_beyond="now")
    rows = schedule(
        music,
        INITIAL,
        [section_action(0, "beyond"), level_action(4 * BAR - 1, 1)],
        2 * FRAMES,
    )
    assert rows[1]["due_frame"] == 4 * BAR and rows[1]["status"] == "applied"
    rows = schedule(
        music,
        INITIAL,
        [section_action(0, "beyond"), level_action(4 * BAR + 10, 1)],
        2 * FRAMES,
    )
    assert rows[1]["due_frame"] == 5 * BAR


def test_non_music_ops_are_ignored_and_input_order_breaks_ties():
    noise = [
        {
            "frame": 5,
            "op": "play",
            "event_id": "coast",
            "emitter": "coast",
            "layer": "ambience",
        },
        {"frame": 6, "op": "marker", "label": "x"},
        {"frame": 7, "op": "move", "emitter": "gull", "position": [0, 0, 0]},
    ]
    assert run(noise + [level_action(330_240, 1)]) == run([level_action(330_240, 1)])
    same = run([level_action(10, 1), level_action(10, 2)])
    assert [r["value"] for r in same] == [1, 2] and same[0]["status"] == "cancelled"


def test_schedule_is_deterministic_and_does_not_mutate_inputs():
    actions = [
        level_action(330_240, 1),
        level_action(700_800, 0),
        section_action(750_000, "beyond"),
    ]
    music, initial = hand_music(), copy.deepcopy(INITIAL)
    snapshot = copy.deepcopy((music, actions))
    a = schedule(music, initial, actions, FRAMES)
    assert a == schedule(music, initial, actions, FRAMES)
    assert (music, actions) == snapshot and initial == INITIAL


def test_level_out_of_range_is_invalid_input():
    with pytest.raises(TideError) as exc:
        run([level_action(10, 3)])
    assert exc.value.code == "INVALID_INPUT"


def test_requests_after_a_non_looping_section_has_ended_stay_pending():
    music = hand_music(shore_to_beyond="now", beyond_loop=False)
    rows = schedule(
        music,
        INITIAL,
        [
            section_action(0, "beyond"),
            level_action(4 * BAR - 1, 1),
            level_action(4 * BAR + 5, 2),
        ],
        3 * FRAMES,
    )
    assert rows[1] == decision(
        "level", 4 * BAR - 1, 4 * BAR, 1, "applied", 4 * BAR, 2400
    )
    assert rows[2]["status"] == "pending" and "resolved_frame" not in rows[2]
