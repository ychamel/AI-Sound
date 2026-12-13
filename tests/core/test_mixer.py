"""Synthetic playback and sample-exact dry mix checks."""

from typing import cast

import numpy as np
import pytest

from tide.common import TideError, pcm16_bytes
from tide.core.mixer import BankView, duck_envelope, render_scene
from tide.core.ports import MusicPort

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
        cast(MusicPort, FakeMusic()),
    )
    return trace, view


class FakeMusic:
    def __init__(self) -> None:
        self.layers: dict[str, np.ndarray] = {}
        self.calls: list[tuple] = []

    def music_layers(
        self,
        music: dict,
        stems: dict[str, np.ndarray],
        initial: dict,
        decisions: list[dict],
        frames: int,
    ) -> dict[str, np.ndarray]:
        self.calls.append((music, stems, initial, decisions, frames))
        return self.layers


def music(trace: dict, view: BankView) -> FakeMusic:
    trace["music"] = {"score_id": "song", "level": 0, "section": "intro"}
    stems = {}
    port = cast(FakeMusic, view.music)
    for i, name in enumerate(["score", "pulse", "crest"]):
        asset = f"asset-{i}"
        stems[name] = {"bus": "child", "gain_db": 0, "min_level": i, "asset_id": asset}
        view.assets[asset] = stereo(np.arange(16) + i)
        port.layers[name] = np.zeros((trace["frames"], 2), np.float32)
    view.scores["song"] = {"stems": stems}
    return port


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
    port = music(trace, view)
    port.layers["score"].fill(0.25)
    view.scores["song"]["stems"]["score"]["gain_db"] = -4
    for bus in view.mix["buses"].values():
        bus["gain_db"] = -2
    expected = 0.25 * 10 ** (-10 / 20)
    a = render_scene(trace, view, "A")
    b = render_scene(trace, view, "B")
    assert set(a.layers) == {"score", "gate"}
    np.testing.assert_array_equal(a.layers["gate"], b.layers["gate"])
    np.testing.assert_array_equal(a.pre_duck["score"], b.pre_duck["score"])
    np.testing.assert_allclose(a.layers["score"], expected)
    np.testing.assert_allclose(b.layers["score"][:, 0], expected * b.duck_gain["child"])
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


def test_saved_decisions_and_dry_layers() -> None:
    trace, view = scene(28)
    trace["plays"] = []
    port = music(trace, view)
    trace["decisions"] = [
        {"kind": "section", "status": "applied", "value": "verse", "resolved_frame": 10},
        {"kind": "level", "status": "cancelled", "value": 1, "resolved_frame": 5},
    ]
    expected = stereo(np.r_[np.full(10, 0.25), np.full(18, -0.5)])
    port.layers["score"] = expected.copy()
    port.layers["pulse"].fill(0.125)
    result = render_scene(trace, view, "A")
    ((score, stems, initial, decisions, frames),) = port.calls
    assert (score, initial, decisions, frames) == (
        view.scores["song"],
        trace["music"],
        trace["decisions"],
        28,
    )
    assert set(stems) == set(score["stems"])
    for name, stem in score["stems"].items():
        assert stems[name] is view.assets[stem["asset_id"]]
    np.testing.assert_array_equal(result.layers["score"], expected)
    np.testing.assert_array_equal(result.mix, expected + 0.125)
    assert set(result.layers) == {"score", "pulse"}
    for _ in range(2):
        score["stems"] = dict(reversed(score["stems"].items()))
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


def test_port_level_entry_and_single_stinger() -> None:
    trace, view = scene(10, "one_shot")
    trace["plays"][0].update(frame=1, layer="stinger")
    port = music(trace, view)
    trace["decisions"] = [
        {
            "kind": "level",
            "status": "applied",
            "value": 1,
            "resolved_frame": 1,
            "fade_frames": 2,
            "stinger_event_id": "gate",
        }
    ]
    samples = [0, 0, 4, 9, 10, 11, 0, 0, 0, 0]
    port.layers["pulse"] = stereo(np.array(samples))
    result = render_scene(trace, view, "A")
    np.testing.assert_array_equal(result.layers["pulse"][:, 0], samples)
    np.testing.assert_array_equal(result.layers["stinger"][:, 0], [0, 0, 1, 2, 3, 0, 0, 0, 0, 0])
