"""Contract and acoustic checks for the authored Tide Gate examples."""

from pathlib import Path

import numpy as np
import pytest

from tests.core.fixtures import fake_ports
from tide.common import SAMPLE_RATE
from tide.core.cue_render import render_cue
from tide.core.dsp import Audio
from tide.core.project import Project, load_project
from tide.core.validate import validate, validate_project

ROOT = Path(__file__).resolve().parents[2] / "examples/tide_gate"


@pytest.fixture(scope="module")
def project() -> Project:
    return load_project(ROOT)


def test_references(project: Project) -> None:
    if (ROOT / "scores/causeway.json").exists():
        assert validate(ROOT)["valid"]
    else:
        errors = validate_project(project, fake_ports())
        assert sorted((e.code, e.path) for e in errors) == [
            ("BAD_REFERENCE", f"scenes/{name}.json#/music/score_id")
            for name in ("replay", "replay_retreat")
        ]
    assert {
        "coast",
        "footstep",
        "gate_unlock",
        "gate_motion",
        "inside",
        "ui_accept",
        "ui_denied",
        "gull",
        "arrival",
        "gate_unlock_bronze",
    } <= project.docs["event"].keys()


def test_replay(project: Project) -> None:
    scene = project.doc("scene", "replay")
    assert scene["frames"] == 960000
    assert scene["music"] == {"score_id": "causeway", "section": "shore", "level": 0}
    for key in ("markers", "expected"):
        assert [item["frame"] for item in scene[key]] == [
            0,
            330240,
            360000,
            480000,
            481680,
            500640,
            534720,
            700800,
            720000,
        ]
    actions = scene["actions"]
    assert [(a["frame"], a["level"]) for a in actions if a["op"] == "level"] == [
        (330240, 1),
        (700800, 0),
    ]
    plays = [a for a in actions if a["op"] == "play"]
    assert {(a["event_id"], a["layer"]) for a in plays} == {
        ("coast", "ambience"),
        ("footstep", "steps"),
        ("gate_unlock", "gate"),
    }
    assert [a["frame"] for a in plays if a["layer"] == "gate"] == [480000]
    assert {a["layer"] for a in plays if not a["frame"]} == {"steps", "ambience"}
    retreat = project.doc("scene", "replay_retreat")
    assert retreat["music"] == scene["music"]
    assert retreat["actions"] == sorted(
        actions + [{"op": "cancel", "target": "level", "frame": 345000}],
        key=lambda a: a["frame"],
    )


def test_aligned_directions(project: Project) -> None:
    for direction, suffix in (("glass", ""), ("bronze", "_bronze")):
        scene = project.doc("scene", "moment_" + direction)
        assert scene["frames"] == 192000 and "music" not in scene
        (action,) = scene["actions"]
        assert action["op"] == "play" and action["frame"] == 48000
        event = project.doc("event", action["event_id"])
        assert event["id"] == "gate_unlock" + suffix
        assert event["takes"][0]["cue_id"] == "gate_chime" + suffix


def centroid(audio: Audio) -> float:
    magnitude = np.abs(np.fft.rfft(audio, axis=0)).mean(axis=1)
    hz = np.fft.rfftfreq(len(audio), 1 / SAMPLE_RATE)
    return float(np.average(hz, weights=magnitude))


def test_synthesis(project: Project) -> None:
    reader = fake_ports().sources.read_native
    centers = {}
    for name, cue in project.docs["cue"].items():
        audio = render_cue(cue, reader)
        assert np.array_equal(audio, render_cue(cue, reader)), name
        assert 0.1 < np.max(np.abs(audio)) < 0.9, name
        assert np.sqrt(np.mean(audio**2)) > 0.005, name
        centers[name] = centroid(audio)
        if name.startswith(("gate_chime", "ui_")):
            assert np.max(np.abs(audio[:240])) > 0.05, name
        if "loop" in cue:
            start, end = cue["loop"]
            seam = np.abs(audio[start] - audio[end - 1])
            steps = np.abs(np.diff(audio[start:end], axis=0))
            assert np.all(seam < 3 * np.median(steps, axis=0)), name
    assert centers["gate_chime"] > centers["gate_chime_bronze"]
    for material in ("wood", "stone"):
        assert len({centers[f"footstep_{material}_{i}"] for i in "abc"}) == 3
    assert max(centers[f"footstep_wood_{i}"] for i in "abc") < min(
        centers[f"footstep_stone_{i}"] for i in "abc"
    )
