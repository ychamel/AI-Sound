"""Writes vectors/transition_vectors.json: hand-derived transport and gain vectors shared with Core and Godot.

Expected values are written out by hand from the rules in plan/music/spec/transport.md and playback.md (96 BPM,
4/4: beat 30 000 frames, bar 120 000), not produced by tide.music. Run `python tests/music/make_vectors.py`.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from music_fixtures import INITIAL, decision, hand_music

OUT = Path(__file__).parent / "vectors" / "transition_vectors.json"
FADE, SFADE = 2400, 24_000


def req(frame, op, value=None, target=None):
    row = {"frame": frame, "op": op}
    if op == "level" or op == "section":
        row["value"] = value
    else:
        row["target"] = target
    return row


def lv(request, due, value, status, resolved):
    return decision("level", request, due, value, status, resolved, FADE)


def sec(request, due, value, status, resolved, stinger=True, fade=SFADE):
    return decision(
        "section",
        request,
        due,
        value,
        status,
        resolved,
        fade,
        "arrival" if stinger and value == "beyond" else None,
    )


def state_from(rows, frame, music):
    """Independent derivation of {section, level, score_frame} from applied rows."""
    sections = {s["id"]: s for s in music["sections"]}
    section, entered, level = INITIAL["section"], 0, INITIAL["level"]
    for row in rows:
        if row["status"] == "applied" and row["resolved_frame"] <= frame:
            if row["kind"] == "level":
                level = row["value"]
            else:
                section, entered = row["value"], row["resolved_frame"]
    s = sections[section]
    length = s["end_frame"] - s["start_frame"]
    offset = (frame - entered) % length if s["loop"] else min(frame - entered, length)
    return {
        "frame": frame,
        "section": section,
        "level": level,
        "score_frame": s["start_frame"] + offset,
    }


CASES = [
    (
        "fixed_proof_pulse_in_and_out",
        "bar",
        960_000,
        [req(330_240, "level", 1), req(700_800, "level", 0)],
        [
            lv(330_240, 360_000, 1, "applied", 360_000),
            lv(700_800, 720_000, 0, "applied", 720_000),
        ],
        [0, 330_240, 359_999, 360_000, 719_999, 720_000, 959_999],
    ),
    (
        "retreat_cancels_pending_level",
        "bar",
        960_000,
        [req(330_240, "level", 1), req(350_000, "level", 0)],
        [lv(330_240, 360_000, 1, "cancelled", 350_000)],
        [350_000, 360_000, 480_000],
    ),
    (
        "cancel_op_clears_pending_and_idle_cancel_is_ignored",
        "bar",
        960_000,
        [
            req(100, "cancel", target="level"),
            req(330_240, "level", 1),
            req(340_000, "cancel", target="level"),
        ],
        [lv(330_240, 360_000, 1, "cancelled", 340_000)],
        [340_000, 360_000],
    ),
    (
        "exact_boundary_applies_immediately",
        "bar",
        960_000,
        [req(360_000, "level", 1)],
        [lv(360_000, 360_000, 1, "applied", 360_000)],
        [359_999, 360_000],
    ),
    (
        "late_request_waits_for_next_bar",
        "bar",
        960_000,
        [req(360_001, "level", 1)],
        [lv(360_001, 480_000, 1, "applied", 480_000)],
        [360_001, 479_999, 480_000],
    ),
    (
        "beat_quantize",
        "beat",
        960_000,
        [req(300_001, "level", 1)],
        [lv(300_001, 330_000, 1, "applied", 330_000)],
        [329_999, 330_000],
    ),
    (
        "now_quantize",
        "now",
        960_000,
        [req(300_001, "level", 1)],
        [lv(300_001, 300_001, 1, "applied", 300_001)],
        [300_000, 300_001],
    ),
    (
        "new_target_supersedes_pending",
        "bar",
        960_000,
        [req(100_000, "level", 1), req(110_000, "level", 2)],
        [
            lv(100_000, 120_000, 1, "cancelled", 110_000),
            lv(110_000, 120_000, 2, "applied", 120_000),
        ],
        [119_999, 120_000],
    ),
    (
        "repeated_target_while_pending_is_ignored",
        "bar",
        960_000,
        [req(100_000, "level", 1), req(110_000, "level", 1)],
        [lv(100_000, 120_000, 1, "applied", 120_000)],
        [119_999, 120_000],
    ),
    (
        "current_value_when_idle_is_ignored",
        "bar",
        960_000,
        [req(1_000, "level", 0)],
        [],
        [0, 1_000],
    ),
    (
        "pending_beyond_the_end_stays_pending",
        "bar",
        960_000,
        [req(900_000, "level", 1), req(959_999, "level", 2)],
        [
            lv(900_000, 960_000, 1, "cancelled", 959_999),
            lv(959_999, 960_000, 2, "pending", None),
        ],
        [959_999],
    ),
    (
        "spent_boundary_waits_for_the_next",
        "bar",
        960_000,
        [req(330_240, "level", 1), req(360_000, "level", 0)],
        [
            lv(330_240, 360_000, 1, "applied", 360_000),
            lv(360_000, 480_000, 0, "applied", 480_000),
        ],
        [360_000, 479_999, 480_000],
    ),
    (
        "simultaneous_due_level_and_section_apply_in_request_order",
        "bar",
        1_440_000,
        [req(100_000, "level", 1), req(105_000, "section", "beyond")],
        [
            lv(100_000, 120_000, 1, "applied", 120_000),
            sec(105_000, 120_000, "beyond", "applied", 120_000),
        ],
        [119_999, 120_000, 150_000],
    ),
    (
        "cancel_section_leaves_level_alone",
        "bar",
        960_000,
        [
            req(100_000, "level", 1),
            req(105_000, "section", "beyond"),
            req(110_000, "cancel", target="section"),
        ],
        [
            lv(100_000, 120_000, 1, "applied", 120_000),
            sec(105_000, 120_000, "beyond", "cancelled", 110_000),
        ],
        [119_999, 120_000, 130_000],
    ),
    (
        "section_back_to_current_clears_pending_section",
        "bar",
        960_000,
        [req(100_000, "section", "beyond"), req(110_000, "section", "shore")],
        [sec(100_000, 120_000, "beyond", "cancelled", 110_000)],
        [119_999, 120_000],
    ),
    (
        "section_with_stinger_then_return_without",
        "bar",
        1_440_000,
        [req(100_000, "section", "beyond"), req(700_000, "section", "shore")],
        [
            sec(100_000, 120_000, "beyond", "applied", 120_000),
            sec(700_000, 720_000, "shore", "applied", 720_000),
        ],
        [119_999, 120_000, 143_999, 600_000, 600_001, 719_999, 720_000, 730_000],
    ),
    (
        "pending_level_recomputed_after_an_immediate_section_change",
        "section_now",
        1_440_000,
        [req(90_000, "level", 1), req(100_000, "section", "beyond")],
        [
            lv(90_000, 220_000, 1, "applied", 220_000),
            sec(100_000, 100_000, "beyond", "applied", 100_000),
        ],
        [99_999, 100_000, 219_999, 220_000],
    ),
    (
        "loop_wrap_end_is_a_boundary",
        "section_now",
        1_440_000,
        [req(0, "section", "beyond"), req(479_999, "level", 1)],
        [
            sec(0, 0, "beyond", "applied", 0),
            lv(479_999, 480_000, 1, "applied", 480_000),
        ],
        [0, 479_999, 480_000, 480_001],
    ),
    (
        "loop_wrap_just_after_the_wrap",
        "section_now",
        1_440_000,
        [req(0, "section", "beyond"), req(480_010, "level", 1)],
        [
            sec(0, 0, "beyond", "applied", 0),
            lv(480_010, 600_000, 1, "applied", 600_000),
        ],
        [480_010, 599_999, 600_000],
    ),
    ("shore_loops_at_its_end", "bar", 1_000_000, [], [], [959_999, 960_000, 960_007]),
]


def build_case(name, music_key, frames, requests, decisions, state_frames, musics):
    music = musics[music_key]
    return {
        "name": name,
        "music": music_key,
        "initial": INITIAL,
        "frames": frames,
        "requests": requests,
        "expected_decisions": decisions,
        "expected_state_at": [state_from(decisions, f, music) for f in state_frames],
    }


def pause_case(musics):
    """Wall clock: request level 1 at 330 240, pause at 340 240 for 500 000 wall frames; due and resolved frames are transport frames."""
    decisions = [lv(330_240, 360_000, 1, "applied", 360_000)]
    music = musics["bar"]
    return {
        "name": "pause_freezes_pending_work_and_resume_matches_an_unpaused_run",
        "music": "bar",
        "initial": INITIAL,
        "frames": 960_000,
        "requests": [req(330_240, "level", 1)],
        "pause": [{"at_wall": 340_240, "frames": 500_000}],
        "notes": "Requests and at_wall are wall frames; frames, decisions and expected_state_at.frame are transport frames. During a pause the transport frame stays at 340240.",
        "expected_decisions": decisions,
        "expected_state_at": [
            state_from(decisions, f, music)
            for f in (340_240, 359_999, 360_000, 400_000)
        ],
    }


def gain_cases():
    """Gate gain per stem and per-voice gains on a transport frame, following playback.md."""
    pulse_on = [lv(330_240, 360_000, 1, "applied", 360_000)]
    release = pulse_on + [lv(700_800, 720_000, 0, "applied", 720_000)]
    reversal = [
        lv(0, 360_000, 1, "applied", 360_000),
        lv(361_000, 361_200, 0, "applied", 361_200),
    ]
    cross = [sec(100_000, 120_000, "beyond", "applied", 120_000)]
    r = math.pi / 2
    voice = lambda section, score_frame, gain: {
        "section": section,
        "score_frame": score_frame,
        "gain": gain,
    }
    return [
        {
            "name": "pulse_gate_ramps_linearly_from_the_bar_line",
            "music": "bar",
            "initial": INITIAL,
            "decisions": pulse_on,
            "probes": [
                {"frame": f, "stem": "pulse", "expected_gate_gain": g}
                for f, g in [
                    (359_999, 0.0),
                    (360_000, 0.0),
                    (360_600, 0.25),
                    (361_200, 0.5),
                    (362_400, 1.0),
                    (500_000, 1.0),
                ]
            ]
            + [
                {"frame": f, "stem": "score", "expected_gate_gain": 1.0}
                for f in (0, 360_000, 500_000)
            ]
            + [
                {"frame": f, "stem": "crest", "expected_gate_gain": 0.0}
                for f in (0, 500_000)
            ],
        },
        {
            "name": "pulse_release_fades_out",
            "music": "bar",
            "initial": INITIAL,
            "decisions": release,
            "probes": [
                {"frame": f, "stem": "pulse", "expected_gate_gain": g}
                for f, g in [
                    (719_999, 1.0),
                    (720_000, 1.0),
                    (721_200, 0.5),
                    (722_400, 0.0),
                    (800_000, 0.0),
                ]
            ],
        },
        {
            "name": "reversal_mid_fade_ramps_from_the_current_gain",
            "music": "bar",
            "initial": INITIAL,
            "decisions": reversal,
            "probes": [
                {"frame": f, "stem": "pulse", "expected_gate_gain": g}
                for f, g in [
                    (361_200, 0.5),
                    (361_800, 0.375),
                    (362_400, 0.25),
                    (363_599, 0.5 / 2400),
                    (363_600, 0.0),
                ]
            ],
        },
        {
            "name": "section_crossfade_is_equal_power_and_old_voice_keeps_looping",
            "music": "bar",
            "initial": INITIAL,
            "decisions": cross,
            "probes": [
                {
                    "frame": 119_999,
                    "stem": "score",
                    "expected_gate_gain": 1.0,
                    "expected_voice_gains": [voice("shore", 119_999, 1.0)],
                },
                {
                    "frame": 120_000,
                    "stem": "score",
                    "expected_gate_gain": 1.0,
                    "expected_voice_gains": [
                        voice("shore", 120_000, 1.0),
                        voice("beyond", 960_000, 0.0),
                    ],
                },
                {
                    "frame": 126_000,
                    "stem": "score",
                    "expected_gate_gain": 1.0,
                    "expected_voice_gains": [
                        voice("shore", 126_000, math.cos(r * 0.25)),
                        voice("beyond", 966_000, math.sin(r * 0.25)),
                    ],
                },
                {
                    "frame": 132_000,
                    "stem": "score",
                    "expected_gate_gain": 1.0,
                    "expected_voice_gains": [
                        voice("shore", 132_000, math.cos(r * 0.5)),
                        voice("beyond", 972_000, math.sin(r * 0.5)),
                    ],
                },
                {
                    "frame": 144_000,
                    "stem": "score",
                    "expected_gate_gain": 1.0,
                    "expected_voice_gains": [voice("beyond", 984_000, 1.0)],
                },
                {
                    "frame": 120_000 + 480_000 + 5,
                    "stem": "score",
                    "expected_gate_gain": 1.0,
                    "expected_voice_gains": [voice("beyond", 960_005, 1.0)],
                },
            ],
        },
        {
            "name": "shore_wraps_while_it_fades_out",
            "music": "bar",
            "initial": INITIAL,
            "decisions": [sec(0, 959_000, "beyond", "applied", 959_000)],
            "probes": [
                {
                    "frame": 965_000,
                    "stem": "score",
                    "expected_gate_gain": 1.0,
                    "expected_voice_gains": [
                        voice("shore", 5_000, math.cos(r * 6_000 / SFADE)),
                        voice("beyond", 966_000, math.sin(r * 6_000 / SFADE)),
                    ],
                }
            ],
        },
        {
            "name": "non_looping_section_is_silent_after_its_end",
            "music": "beyond_once",
            "initial": INITIAL,
            "decisions": [
                decision(
                    "section",
                    100_000,
                    120_000,
                    "beyond",
                    "applied",
                    120_000,
                    0,
                    "arrival",
                )
            ],
            "probes": [
                {
                    "frame": f,
                    "stem": "score",
                    "expected_gate_gain": 1.0,
                    "expected_voice_gains": v,
                }
                for f, v in [
                    (120_000 + 480_000 - 1, [voice("beyond", 1_439_999, 1.0)]),
                    (120_000 + 480_000, []),
                    (900_000, []),
                ]
            ],
        },
    ]


def main() -> None:
    musics = {
        "bar": hand_music(),
        "beat": hand_music(level_quantize="beat"),
        "now": hand_music(level_quantize="now"),
        "section_now": hand_music(shore_to_beyond="now"),
        "beyond_once": hand_music(beyond_loop=False),
    }
    cases = [build_case(*c, musics) for c in CASES] + [pause_case(musics)]
    doc = {
        "version": 1,
        "sample_rate": 48_000,
        "bpm": 96,
        "notes": [
            "schedule vectors: feed requests (frame, op level|section|cancel, value|target) in order to a transport that starts at transport frame 0 with `initial`; frames is the end of the run; compare to expected_decisions and expected_state_at.",
            "Decision rows are trace.v1 rows; a key with no value is absent. state is sampled after pending work due at that frame was applied.",
            "gain vectors: replay the applied decisions; expected_gate_gain is the level gate of the stem and expected_voice_gains the active section voices (a voice at gain 0 may be omitted); the layer sample on a constant-1 stem equals gate * sum(voice gains).",
        ],
        "musics": musics,
        "schedule_cases": cases,
        "gain_cases": gain_cases(),
    }
    OUT.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
