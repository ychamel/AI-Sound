"""Synthetic playback and sample-exact dry mix checks."""

import numpy as np
import pytest

from tide.common import TideError, pcm16_bytes
from tide.core.mixer import BankView, duck_envelope, render_scene

DUCK = {
    "trigger": "gate",
    "bus": "music",
    "depth_db": -5,
    "attack_frames": 1680,
    "hold_frames": 18960,
    "release_frames": 34080,
}


def stereo(samples: np.ndarray) -> np.ndarray:
    return np.repeat(samples[:, None], 2, axis=1).astype(np.float32)


def scene(frames: int, behavior: str = "bed") -> tuple[dict, BankView]:
    event = {"bus": "master", "behavior": behavior, "spatial": False, "release_frames": 4}
    play = {
        "frame": 0,
        "event_id": "gate",
        "emitter": "door",
        "layer": "gate",
        "params": {},
        "status": "played",
        "cue_id": "body",
        "asset_id": "body",
        "gain_db": 0,
        "pitch_st": 0,
        "position": [1, 0, 0],
    }
    trace = {
        "frames": frames,
        "plays": [play],
        "listener": [0, 0, 0],
        "actions": [],
        "decisions": [],
    }
    buses = {
        name: {"parent": parent, "gain_db": 0}
        for name, parent in zip(["master", "music", "child"], [None, "master", "music"])
    }
    mix = {
        "buses": buses,
        "profiles": {"A": [], "B": [DUCK]},
        "spatial": {"reference_m": 1, "max_m": 4},
    }
    view = BankView(
        {"gate": event},
        {"body": {"asset_id": "body", "loop": [1, 4]}},
        {"body": stereo(np.array([0, 1, 2, 3]))},
        {},
        mix,
    )
    return trace, view


def music(trace: dict, view: BankView, samples: np.ndarray, length: int) -> None:
    trace["music"] = {"score_id": "song", "level": 0, "section": "intro"}
    stems = {
        name: {"bus": "child", "gain_db": 0, "min_level": i, "asset_id": "song"}
        for i, name in enumerate(["score", "pulse", "crest"])
    }
    sections = [
        {"id": "intro", "start_frame": 0, "end_frame": length, "loop": True},
        {"id": "verse", "start_frame": length, "end_frame": len(samples), "loop": True},
    ]
    view.scores["song"] = {"stems": stems, "sections": sections}
    view.assets["song"] = stereo(samples)


def test_duck() -> None:
    a = duck_envelope(60000, [100], DUCK)
    b = duck_envelope(60000, [1500], DUCK)
    assert a.dtype == np.float64
    np.testing.assert_allclose(
        a[[100, 940, 1780, 20740, 37780, 54820]], 10 ** (np.array([0, -2.5, -5, -5, -2.5, 0]) / 20)
    )
    np.testing.assert_array_equal(duck_envelope(60000, [100, 1500], DUCK), np.minimum(a, b))


def test_replay() -> None:
    trace, view = scene(960000, "one_shot")
    trace["plays"][0]["frame"] = 480000
    trace["plays"].append(dict(trace["plays"][0], frame=1, status="dropped"))
    music(trace, view, np.full(20, 0.25), 10)
    a = render_scene(trace, view, "A")
    b = render_scene(trace, view, "B")
    assert set(a.layers) == {"score", "gate"}
    np.testing.assert_array_equal(a.layers["gate"], b.layers["gate"])
    np.testing.assert_array_equal(a.pre_duck["score"], b.pre_duck["score"])
    np.testing.assert_allclose(b.layers["score"][:, 0], 0.25 * b.duck_gain["child"])
    assert b.duck_gain["child"][481680] == pytest.approx(10 ** (-5 / 20))
    for x, y in [(a.mix, b.mix), (a.layers["score"], b.layers["score"])]:
        assert x.dtype == y.dtype == np.float32
        for left, right in [
            (x, y),
            (
                np.frombuffer(pcm16_bytes(x), "<i2").reshape(-1, 2),
                np.frombuffer(pcm16_bytes(y), "<i2").reshape(-1, 2),
            ),
        ]:
            diff = np.flatnonzero(np.any(left != right, axis=1))
            assert 480000 < diff[0] < diff[-1] < 534720


def test_sections_and_level() -> None:
    trace, view = scene(28)
    trace["plays"] = []
    x = np.arange(8)
    a, b = np.sin(x * np.pi / 4), np.sin(x * np.pi / 2)
    music(trace, view, np.r_[a, b], 8)
    trace["decisions"] = [
        {"kind": kind, "status": "applied", "value": value, "resolved_frame": t, "fade_frames": 4}
        for kind, value, t in [("section", "verse", 10), ("level", 1, 5), ("level", 0, 7)]
    ]
    result = render_scene(trace, view, "A")
    expected = np.r_[a, a[:2], np.resize(b, 18)]
    expected[10:14] += (a[2:6] - b[:4]) * (1 - np.arange(4) / 4)
    np.testing.assert_allclose(result.layers["score"][:, 0], expected, atol=1e-7)
    level = np.interp(np.arange(28), [5, 7, 11], [0, 0.5, 0])
    np.testing.assert_allclose(result.layers["pulse"][:, 0], expected * level, atol=1e-7)
    for _ in range(2):
        view.scores["song"]["stems"] = dict(reversed(view.scores["song"]["stems"].items()))
        np.testing.assert_array_equal(result.mix, render_scene(trace, view, "A").mix)


def test_spatial() -> None:
    trace, view = scene(1500)
    view.events["gate"]["spatial"] = True
    view.assets["body"][:] = [0, 2]
    trace["actions"] = [
        {"op": "move", "emitter": "door", "frame": 1, "position": [2, 0, 0]},
        {"op": "listener", "frame": 500, "position": [-10, 0, 0]},
    ]
    audio = render_scene(trace, view, "A").mix
    np.testing.assert_allclose(audio[:, 0], 0, atol=1e-7)
    np.testing.assert_allclose(audio[[0, 241, 481, 980], 1], [1, 0.75, 0.5, 0.25])


def test_steal() -> None:
    trace, view = scene(600)
    trace["plays"].append(dict(trace["plays"][0], frame=9, stolen="gate@door@0", layer="new"))
    audio = render_scene(trace, view, "A").layers["gate"][:, 0]
    np.testing.assert_allclose(
        audio, np.resize([1, 2, 3], 600) * np.interp(np.arange(600), [9, 489], [1, 0])
    )


def test_sustain() -> None:
    trace, view = scene(16, "sustain")
    view.events["gate"].update(start_cue_id="in", release_cue_id="out")
    for cue, value in [("in", 5), ("out", 8)]:
        view.assets[cue] = stereo(np.full(2, value))
        view.cues[cue] = {"asset_id": cue}
    trace["actions"] = [{"op": "stop", "frame": 8, "event_id": "gate", "emitter": "door"}]
    np.testing.assert_array_equal(
        render_scene(trace, view, "A").mix[:, 0],
        [5, 5, 1, 2, 3, 1, 2, 3, 1, 1.5, 1.5, 0.25, 8, 8, 0, 0],
    )


def test_modulation() -> None:
    trace, view = scene(12000, "sustain")
    view.assets["body"] = stereo(np.sin(np.arange(1200) * np.pi / 60))
    view.cues["body"]["loop"] = [0, 1200]
    view.events["gate"].update(
        parameters={"speed": {"min": 0, "max": 1, "default": 0}},
        modulation=[
            {"parameter": "speed", "target": k, "range": [0, v]}
            for k, v in [("pitch_st", 12), ("gain_db", -6)]
        ],
    )
    trace["actions"] = [
        {
            "op": "update",
            "event_id": "gate",
            "emitter": "door",
            "frame": 4900,
            "params": {"speed": 1},
        }
    ]
    audio = render_scene(trace, view, "A").mix[:, 0]
    for part, hz in [(audio[:4800], 400), (audio[-4800:], 800)]:
        assert np.argmax(abs(np.fft.rfft(part))) * 10 == hz
    assert audio[4900] == pytest.approx(np.sin(4900 * np.pi / 60))
    assert max(audio[-4800:]) == pytest.approx(10 ** (-6 / 20), abs=0.001)


def test_bad_asset() -> None:
    trace, view = scene(10)
    trace["plays"][0]["asset_id"] = "stale"
    with pytest.raises(TideError):
        render_scene(trace, view, "A")


def test_pitched_one_shot_and_static_chain() -> None:
    trace, view = scene(1200, "one_shot")
    view.events["gate"]["bus"] = "child"
    for bus in view.mix["buses"].values():
        bus["gain_db"] = -2
    trace["plays"][0].update(pitch_st=12, gain_db=-4)
    view.assets["body"] = stereo(np.ones(1200))
    audio = render_scene(trace, view, "A").mix
    np.testing.assert_allclose(audio[100:500], 10 ** (-10 / 20), rtol=1e-6)
    np.testing.assert_array_equal(audio[600:], 0)


def test_nonlooping_section_and_level_entry() -> None:
    trace, view = scene(10)
    trace["plays"] = []
    music(trace, view, np.arange(12), 6)
    trace["music"]["section"] = "verse"
    view.scores["song"]["sections"][1]["loop"] = False
    trace["decisions"] = [
        {"kind": "level", "status": "applied", "value": 1, "resolved_frame": 1, "fade_frames": 2}
    ]
    pulse = render_scene(trace, view, "A").layers["pulse"]
    np.testing.assert_array_equal(pulse[:, 0], [0, 0, 4, 9, 10, 11, 0, 0, 0, 0])
