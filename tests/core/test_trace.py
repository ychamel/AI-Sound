"""Exercise replay, voice arbitration and music scheduling without sibling packages."""

import json
from typing import Any

import pytest

from tide.common import canonical_json
from tide.core.ports import Doc, Ports
from tide.core.trace import compile_trace


def event(name: str, **options: Any) -> Doc:
    return {
        "id": name,
        "behavior": "one_shot",
        "priority": 1,
        "bus": "main",
        "polyphony": 8,
        "cooldown_frames": 0,
        "release_frames": 0,
        "parameters": {},
        "selection": "no_repeat",
        "gain_db": -2,
        "takes": [{"id": i, "cue_id": i} for i in "abc"],
    } | options


def play(frame: int, name: str = "step", emitter: str = "hero", **options: Any) -> Doc:
    return dict(op="play", frame=frame, event_id=name, layer=name, emitter=emitter, **options)


class FakeProject:
    def __init__(self, scene: Doc, events: list[Doc]) -> None:
        self.docs = {"scene": {"test": scene}, "event": {e["id"]: e for e in events}}

    def doc(self, kind: str, id: str) -> Doc:
        return self.docs[kind][id]


class FakeMusic:
    def __init__(self, decisions: list[Doc]) -> None:
        self.decisions = decisions

    def schedule(self, music: Doc, initial: Doc, actions: list[Doc], frames: int) -> list[Doc]:
        assert music == {"id": "score"} and initial["section"] == "shore"
        assert [a["op"] for a in actions] == ["section", "cancel", "level"]
        assert frames == 1000
        return self.decisions


def render(actions: list[Doc], *events: Doc, cap: int = 32, scheduler: Any = None) -> Doc:
    scene: Doc = {
        "id": "test",
        "seed": 23,
        "frames": 1000,
        "listener": [0, 0, 0],
        "emitters": {"hero": [1, 0, 0], "bird": [0, 2, 0]},
        "actions": actions,
        "markers": [],
        "expected": [],
    }
    if scheduler:
        scene["music"] = {"score_id": "score", "section": "shore", "level": 0}
    project: Any = FakeProject(scene, list(events))
    assets = {i: {"asset_id": i * 64, "frames": 11} for i in "abc"}
    mix = {"max_voices": cap, "buses": {"main": {"priority": 2}, "low": {"priority": 1}}}
    unused: Any = None
    return compile_trace(
        project, "test", assets, {"score": {"id": "score"}}, mix, Ports(unused, scheduler)
    )


def test_wildlife_and_cooldown_do_not_consume_takes() -> None:
    step = event("step", cooldown_frames=10)
    baseline = [play(i) for i in range(0, 200, 10)]
    actions = (
        baseline
        + [play(1)]
        + [play(i, name, "bird") for i in range(5, 200, 10) for name in ("step", "gull")]
    )
    trace = render(actions, step, event("gull"))
    hero = [p for p in trace["plays"] if p["emitter"] == "hero"]
    assert hero.pop(1)["reason"] == "cooldown"
    assert hero == render(baseline, step)["plays"]
    data = canonical_json(trace)
    assert json.loads(data) == trace
    assert data == canonical_json(render(actions, step, event("gull")))


def test_voice_ranking_and_event_overflow() -> None:
    plays = render(
        [
            play(0),
            play(0, "step", "bird"),
            play(0, "quiet"),
            play(1),
            play(2, "loud"),
            play(3, "quiet"),
        ],
        event("step", polyphony=2),
        event("quiet", bus="low"),
        event("loud", bus="low", priority=2),
        cap=2,
    )["plays"]
    assert plays[2]["reason"] == plays[5]["reason"] == "voice_budget"
    assert plays[3]["stolen"] == "step@hero@0"
    assert plays[4]["stolen"] == "step@bird@0"


@pytest.mark.parametrize("behavior", ["bed", "sustain"])
def test_release_counts_through_fade_and_tail(behavior: str) -> None:
    loop = event(
        "loop",
        behavior=behavior,
        priority=2,
        start_cue_id="a",
        release_cue_id="b",
        release_frames=4,
    )
    actions = [
        play(0, "loop"),
        {"op": "stop", "event_id": "loop", "emitter": "hero", "frame": 2},
        play(16),
        play(17),
    ]
    start, blocked, accepted = render(actions, loop, event("step"), cap=1)["plays"]
    assert start["interrupted"]
    assert blocked["reason"] == "voice_budget"
    assert accepted == render([play(17)], event("step"))["plays"][0]


def test_positions_modulation_and_rounded_lifetime() -> None:
    step = event(
        "step",
        priority=2,
        parameters={"speed": {"type": "number", "min": 2, "max": 6, "default": 3}},
        takes=[{"id": "one", "cue_id": "a", "gain_db": 1, "pitch_st": 6}],
        modulation=[
            {"parameter": "speed", "target": "pitch_st", "range": [4, 12]},
            {"parameter": "speed", "target": "gain_db", "range": [-4, 0]},
        ],
    )
    move = {"op": "move", "frame": 1, "emitter": "hero", "position": [2, 0, 0]}
    update = {
        "op": "update",
        "frame": 2,
        "event_id": "step",
        "emitter": "hero",
        "params": {"speed": 3},
    }
    actions = [play(7, "other", position=[3, 0, 0]), move, play(1), update, play(6, "other")]
    trace = render(actions, step, event("other"), cap=1)
    assert trace["actions"] == sorted(actions, key=lambda a: a["frame"])
    assert trace["emitters"]["hero"] == [1, 0, 0]
    first, drop, last = trace["plays"]
    assert first["position"] == [2, 0, 0] and last["position"] == [3, 0, 0]
    assert (first["gain_db"], first["pitch_st"]) == (-4, 12)
    assert first["asset_id"] == "a" * 64
    assert drop["reason"] == "voice_budget" and "stolen" not in last


def test_stinger_due_before_input_and_pending_preserved() -> None:
    actions = [
        {"op": "level", "frame": 999, "level": 1},
        {"op": "section", "frame": 0, "section": "end"},
        {"op": "cancel", "frame": 3, "target": "level"},
        play(10),
    ]
    decisions = [
        {
            "kind": "section",
            "status": "applied",
            "request_frame": 0,
            "resolved_frame": 10,
            "due_frame": 10,
            "value": "end",
            "fade_frames": 5,
            "stinger_event_id": "arrival",
        },
        {
            "kind": "level",
            "status": "pending",
            "request_frame": 999,
            "due_frame": 1200,
            "value": 1,
            "fade_frames": 5,
        },
    ]
    trace = render(actions, event("arrival"), event("step"), scheduler=FakeMusic(decisions))
    assert trace["decisions"] == decisions
    stinger, step = trace["plays"]
    assert (stinger["frame"], stinger["emitter"], stinger["layer"]) == (10, "music", "stinger")
    assert step["event_id"] == "step"


def test_immediate_stinger_respects_authored_order() -> None:
    actions = [
        play(0),
        {"op": "section", "frame": 0, "section": "end"},
        play(0, "other"),
        {"op": "cancel", "frame": 1, "target": "level"},
        {"op": "level", "frame": 2, "level": 1},
    ]
    decisions = [
        {
            "kind": "section",
            "status": "applied",
            "request_frame": 0,
            "resolved_frame": 0,
            "value": "end",
            "due_frame": 0,
            "fade_frames": 0,
            "stinger_event_id": "arrival",
        }
    ]
    trace = render(
        actions, event("step"), event("arrival"), event("other"), scheduler=FakeMusic(decisions)
    )
    assert [p["event_id"] for p in trace["plays"]] == ["step", "arrival", "other"]
