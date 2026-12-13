"""The shared transition vectors (also consumed by Core and Godot) hold for tide.music."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from tide.music import MusicTransport, music_layers, schedule, state_at

VECTORS = json.loads(
    (Path(__file__).parent / "vectors" / "transition_vectors.json").read_text(
        encoding="utf-8"
    )
)
MUSICS = VECTORS["musics"]
SCHEDULE = VECTORS["schedule_cases"]
PLAIN = [c for c in SCHEDULE if "pause" not in c]
PAUSED = [c for c in SCHEDULE if "pause" in c]


def actions(case: dict) -> list[dict]:
    out = []
    for r in case["requests"]:
        row = {"frame": r["frame"], "op": r["op"]}
        if r["op"] == "level":
            row["level"] = r["value"]
        elif r["op"] == "section":
            row["section"] = r["value"]
        else:
            row["target"] = r["target"]
        out.append(row)
    return out


@pytest.mark.parametrize("case", PLAIN, ids=[c["name"] for c in PLAIN])
def test_schedule_vector_decisions_and_state(case):
    music = MUSICS[case["music"]]
    rows = schedule(music, case["initial"], actions(case), case["frames"])
    assert rows == case["expected_decisions"]
    for want in case["expected_state_at"]:
        assert state_at(music, case["initial"], rows, want["frame"]) == {
            k: want[k] for k in ("section", "level", "score_frame")
        }


@pytest.mark.parametrize("case", PLAIN, ids=[c["name"] for c in PLAIN])
def test_transport_vector_matches_the_scheduler(case):
    music = MUSICS[case["music"]]
    transport = MusicTransport(music, case["initial"])
    for r in sorted(case["requests"], key=lambda r: r["frame"]):
        transport.advance(r["frame"] - transport.frame)
        if r["op"] == "level":
            transport.request_level(r["value"])
        elif r["op"] == "section":
            transport.request_section(r["value"])
        else:
            transport.cancel(r["target"])
    transport.advance(case["frames"] - 1 - transport.frame)
    decided = transport.decisions()
    assert [d for d in decided if d["status"] != "pending"] == [
        d for d in case["expected_decisions"] if d["status"] != "pending"
    ]


@pytest.mark.parametrize("case", PAUSED, ids=[c["name"] for c in PAUSED])
def test_pause_vector(case):
    music = MUSICS[case["music"]]
    transport = MusicTransport(music, case["initial"])
    wall = 0
    pauses = {p["at_wall"]: p["frames"] for p in case["pause"]}
    for r in sorted(case["requests"], key=lambda r: r["frame"]):
        transport.advance(r["frame"] - wall)
        wall = r["frame"]
        (transport.request_level if r["op"] == "level" else transport.request_section)(
            r["value"]
        )
    for at, frames in sorted(pauses.items()):
        transport.advance(at - wall)
        transport.pause()
        transport.advance(frames)
        assert transport.frame == at
        transport.resume()
        wall = at + frames
    transport.advance(case["frames"] - transport.frame)
    assert transport.decisions() == case["expected_decisions"]
    for want in case["expected_state_at"]:
        fresh = MusicTransport(music, case["initial"])
        for r in case["requests"]:
            fresh.advance(r["frame"] - fresh.frame)
            fresh.request_level(r["value"])
        fresh.advance(want["frame"] - fresh.frame)
        state = fresh.state()
        assert {k: state[k] for k in ("section", "level", "score_frame")} == {
            k: want[k] for k in ("section", "level", "score_frame")
        }


GAINS = [pytest.param(c, id=c["name"]) for c in VECTORS["gain_cases"]]


@pytest.mark.parametrize("case", GAINS)
def test_gain_vectors_on_constant_stems(case):
    music = MUSICS[case["music"]]
    frames = max(p["frame"] for p in case["probes"]) + 1
    ones = {k: np.ones((music["frames"], 2), np.float32) for k in music["stems"]}
    layers = music_layers(music, ones, case["initial"], case["decisions"], frames)
    for probe in case["probes"]:
        voices = probe.get("expected_voice_gains")
        want = probe["expected_gate_gain"] * (
            sum(v["gain"] for v in voices) if voices is not None else 1.0
        )
        got = float(layers[probe["stem"]][probe["frame"], 0])
        assert got == pytest.approx(want, abs=2e-6), probe
