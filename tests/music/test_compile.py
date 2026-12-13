"""T2 acceptance: compile_score builds the bank `Music` document."""

from __future__ import annotations

import json

from music_fixtures import BAR, base_score
from test_clock import reference_frame

from tide.music import compile_score


def test_compiled_music_matches_the_fixed_proof_grid():
    music = compile_score(base_score())
    assert (
        music["id"] == "causeway"
        and music["frames"] == 12 * BAR
        and music["ppq"] == 960
    )
    assert music["meter"] == [4, 4]
    assert music["tempo"] == [{"tick": 0, "bpm": 96, "frame": 0}]
    assert music["bars"] == list(range(0, 12 * BAR + 1, BAR))
    assert music["beats"] == list(range(0, 12 * BAR + 1, BAR // 4))
    assert music["bars"][3] == 360_000 and music["bars"][6] == 720_000
    assert music["sections"] == [
        {"id": "shore", "start_frame": 0, "end_frame": 8 * BAR, "loop": True},
        {"id": "beyond", "start_frame": 8 * BAR, "end_frame": 12 * BAR, "loop": True},
    ]
    assert music["level_quantize"] == "bar" and music["fade_frames"] == 2400


def test_stems_carry_routing_only_and_transitions_are_copied():
    music = compile_score(base_score())
    assert music["stems"] == {
        "score": {"bus": "music", "gain_db": 0, "min_level": 0},
        "pulse": {"bus": "music", "gain_db": -3, "min_level": 1},
        "crest": {"bus": "music", "gain_db": -6, "min_level": 2},
    }
    assert music["transitions"][0] == {
        "from": "shore",
        "to": "beyond",
        "quantize": "bar",
        "fade_frames": 24000,
        "stinger_event_id": "arrival",
    }
    assert "stinger_event_id" not in music["transitions"][1]


def test_output_is_plain_json_and_does_not_mutate_the_score():
    score = base_score()
    before = json.dumps(score, sort_keys=True)
    music = compile_score(score)
    assert json.dumps(score, sort_keys=True) == before
    text = json.dumps(music, allow_nan=False)
    assert json.loads(text) == music
    assert all(type(f) is int for f in music["bars"] + music["beats"])


def test_tempo_map_frames_follow_the_clock():
    score = base_score()
    score["tempo"] = [
        {"tick": 0, "bpm": 120},
        {"tick": 2 * 3840, "bpm": 60},
        {"tick": 5 * 3840, "bpm": 133.3},
    ]
    music = compile_score(score)
    assert [t["frame"] for t in music["tempo"]] == [
        reference_frame(score["tempo"], t["tick"]) for t in score["tempo"]
    ]
    assert music["bars"][2] == reference_frame(score["tempo"], 2 * 3840)
    assert (
        music["frames"]
        == music["bars"][-1]
        == reference_frame(score["tempo"], 12 * 3840)
    )
