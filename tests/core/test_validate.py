"""Whole and targeted validation through the public API."""

import json
from pathlib import Path

import pytest

from tests.core.fixtures import (
    FakeMusic,
    FakeSources,
    add_score,
    fake_ports,
    make_project,
)
from tide.common import TideError
from tide.core.deps import closure
from tide.core.ports import Doc, Ports
from tide.core.project import load_project
from tide.core.validate import ValidationFailed, validate

C = "cues/tone.json"
E = "events/footstep.json"
S = "scenes/replay.json"
M = "mix.json"
D = "INVALID_DOCUMENT"
R = "BAD_REFERENCE"
B = "BAD_ROUTE"
I = "INVALID_INPUT"
DUCK = {
    "trigger": "footstep",
    "bus": "music",
    "depth_db": -6,
    "attack_frames": 1,
    "hold_frames": 0,
    "release_frames": 1,
}
SOURCE = {
    "type": "source",
    "source_id": "a" * 64,
    "start_native": 0,
    "end_native": 10,
    "offset_frame": 0,
    "frames": 10,
    "gain_db": 0,
    "attack_frames": 0,
    "release_frames": 0,
}


def change(root: Path, file: str, field: str, value: object) -> None:
    path = root / file
    doc = json.loads(path.read_text())
    item = doc
    *parents, key = field.split("/")
    for name in parents:
        item = item[int(name) if name.isdigit() else name]
    item[key] = value
    path.write_text(json.dumps(doc))


def problem(root: Path, code: str, path: str, ports: Ports | None = None) -> TideError:
    with pytest.raises(ValidationFailed) as exc:
        validate(root, ports=ports or fake_ports())
    errors = exc.value.errors
    assert any(e.code == code and e.path == path and e.hint for e in errors), errors
    return next(e for e in errors if e.path == path and e.code == code)


def test_target(tmp_path: Path) -> None:
    root = make_project(tmp_path, cue={"loop": [0, 4800]})
    assert validate(root) == {"valid": True, "documents": 5}
    (root / "events/gull.json").write_text("{}")
    (root / S).write_text("{")
    assert closure(root, "event:footstep").events == ["footstep"]
    assert validate(root, "event:footstep") == {"valid": True, "documents": 4}
    assert len(load_project(root, only={("cue", "tone")}).files) == 3
    with pytest.raises(ValidationFailed) as exc:
        validate(root)
    assert len(exc.value.errors) == 2
    assert exc.value.code == exc.value.errors[0].code


def test_palette(tmp_path: Path) -> None:
    (make_project(tmp_path) / "palette.json").unlink()
    problem(tmp_path, R, "palette.json#")


@pytest.mark.parametrize(
    ("file", "field", "value", "code"),
    [
        (C, "loop", [1, 1], "BAD_LOOP"),
        (C, "loop", [0, 4801], "BAD_LOOP"),
        (C, "layers/0/offset_frame", 1, D),
        (C, "layers/0/attack_frames", 4800, D),
        (M, "buses/master/parent", "music", B),
        (M, "buses/music/parent", None, B),
        (M, "buses/music/parent", "missing", B),
        (M, "buses/music/parent", "music", B),
        (M, "max_voices", 0, D),
        (M, "spatial/max_m", 1, D),
        (E, "bus", "fole", B),
        (E, "start_cue_id", "lost", R),
        (E, "release_cue_id", "lost", R),
        (E, "takes/0/cue_id", "lost", R),
        (E, "takes/1/id", "stone_0", D),
        (E, "parameters/surface/default", "mud", D),
        (E, "takes/0/when/surface", "mud", I),
        (E, "takes/0/when/invalid", True, I),
        (E, "gain_db", 24.1, D),
        (S, "actions/0/frame", 9600, D),
        (S, "actions/0/event_id", "gone", R),
        (S, "actions/0/emitter", "gone", R),
        (S, "actions/0/layer", "Steps", D),
    ],
)
def test_field(tmp_path: Path, file: str, field: str, value: object, code: str) -> None:
    change(make_project(tmp_path), file, field, value)
    problem(tmp_path, code, f"{file}#/{field}")


@pytest.mark.parametrize("key", ["hz", "end_hz"])
def test_pitch(tmp_path: Path, key: str) -> None:
    change(make_project(tmp_path), C, "layers/0/pitch_st", 12)
    change(tmp_path, C, f"layers/0/{key}", 12000)
    problem(tmp_path, D, f"{C}#/layers/0/{key}")


def test_native(tmp_path: Path) -> None:
    root = make_project(tmp_path, cue={"layers": [SOURCE]})
    assert closure(root, "cue:tone").sources == ["a" * 64]
    problem(root, "MISSING_SOURCE", C + "#/layers/0/source_id")
    problem(
        root,
        R,
        C + "#/layers/0/end_native",
        Ports(FakeSources({"a" * 64: {"frames": 9}}), FakeMusic()),
    )


@pytest.mark.parametrize(("key", "code"), [("trigger", R), ("bus", B)])
def test_duck(tmp_path: Path, key: str, code: str) -> None:
    root = make_project(
        tmp_path, mix={"profiles": {"A": [], "B": [DUCK | {key: "gone"}]}}
    )
    problem(root, code, M + "#/profiles/B/0/" + key)
    assert validate(root, "cue:tone")["valid"]


@pytest.mark.parametrize("behavior", ["bed", "sustain"])
def test_body(tmp_path: Path, behavior: str) -> None:
    problem(
        make_project(tmp_path, event={"behavior": behavior}),
        "BAD_LOOP",
        E + "#/takes/0/cue_id",
    )


def test_coverage(tmp_path: Path) -> None:
    root = make_project(tmp_path)
    change(root, E, "parameters/wet", {"type": "boolean", "default": False})
    for i in (0, 1):
        change(root, E, f"takes/{i}/when/wet", False)
    error = problem(root, D, E + "#/takes")
    assert "stone" in error.message and "True" in error.message


@pytest.mark.parametrize(
    ("field", "limits"), [("gain_db", [-120, 25]), ("pitch_st", [0, 96])]
)
def test_modulation(tmp_path: Path, field: str, limits: list[int]) -> None:
    root = make_project(
        tmp_path,
        event={
            "modulation": [{"target": field, "range": limits, "parameter": "speed"}]
        },
    )
    problem(root, R, E + "#/modulation/0/parameter")
    change(
        root,
        E,
        "parameters/speed",
        {"type": "number", "min": 0, "max": 1, "default": 2},
    )
    problem(root, D, E + "#/parameters/speed/default")
    change(root, E, "parameters/speed/default", 1)
    problem(root, D, E + "#/takes/1")


@pytest.mark.parametrize("params", [{"speed": True}, {"surface": "sand"}])
def test_params(tmp_path: Path, params: Doc) -> None:
    change(make_project(tmp_path), S, "actions/0/params", params)
    problem(tmp_path, I, S + "#/actions/0/params/" + next(iter(params)))


@pytest.mark.parametrize("op", ["stop", "update"])
def test_earlier(tmp_path: Path, op: str) -> None:
    action = {"op": op, "event_id": "footstep", "emitter": "player", "frame": 0}
    if op == "update":
        action["params"] = {}
    problem(
        make_project(tmp_path, scene={"actions": [action]}),
        R,
        S + "#/actions/0/event_id",
    )


def test_order(tmp_path: Path) -> None:
    move = {"op": "move", "frame": 4, "position": [1, 0, 1], "emitter": "new"}
    play = dict(move, op="play", frame=3, event_id="footstep", layer="steps")
    root = make_project(tmp_path, scene={"actions": [move, play]})
    assert validate(root)["valid"]
    change(root, S, "actions/0/frame", 2)
    problem(root, R, S + "#/actions/0/emitter")


def test_music(tmp_path: Path) -> None:
    root = make_project(
        tmp_path,
        scene={
            "actions": [{"op": "level", "level": 1, "frame": 0}],
            "markers": [{"frame": 9600, "label": "late"}],
        },
    )
    problem(root, R, S + "#/actions/0/op")
    problem(root, D, S + "#/markers/0/frame")
    change(root, S, "music", {"score_id": "song", "section": "bad", "level": 1})
    problem(root, R, S + "#/music/score_id")
    add_score(root)
    problem(root, R, S + "#/music/section")
    change(root, S, "music/level", 3)
    problem(root, D, S + "#/music/level")


def test_score(tmp_path: Path) -> None:
    class Music(FakeMusic):
        def validate_score(
            self,
            score: Doc,
            *,
            records: dict[str, Doc],
            buses: list[str],
            events: list[str],
        ) -> None:
            assert (
                set(records) == {"a" * 64, "b" * 64}
                and "music" in buses
                and events == ["footstep"]
            )
            raise TideError(D, "scores/song.json#/tempo", "Bad tempo", "Adjust bpm.")

    root = make_project(tmp_path)
    add_score(root)
    ports = Ports(FakeSources({k * 64: {"frames": 10} for k in "ab"}), Music())
    problem(root, D, "scores/song.json#/tempo", ports)
    change(root, "scores/song.json", "transitions/0/stinger_event_id", "gone")
    problem(root, R, "scores/song.json#/transitions/0/stinger_event_id", ports)


def test_target_reports_each_broken_reference(tmp_path: Path) -> None:
    root = make_project(
        tmp_path, event={"start_cue_id": "missing", "release_cue_id": "lost"}
    )
    with pytest.raises(ValidationFailed) as exc:
        validate(root, "event:footstep")
    assert {e.path for e in exc.value.errors if e.code == R and e.hint} == {
        E + "#/start_cue_id",
        E + "#/release_cue_id",
    }


def test_shared_modulation_domain(tmp_path: Path) -> None:
    root = make_project(tmp_path)
    change(
        root,
        E,
        "parameters/speed",
        {"type": "number", "min": 0, "max": 1, "default": 0},
    )
    change(
        root,
        E,
        "modulation",
        [
            {"target": "gain_db", "range": limits, "parameter": "speed"}
            for limits in ([0, 24], [24, 0])
        ],
    )
    assert validate(root)["valid"]


def test_cycle_and_bad_route_together(tmp_path: Path) -> None:
    root = make_project(tmp_path, event={"bus": "fole"})
    change(root, M, "buses/music/parent", "signal")
    change(root, M, "buses/signal/parent", "music")
    problem(root, B, M + "#/buses/signal/parent")
    assert "foley" in problem(root, B, E + "#/bus").hint
