"""Revision approvals, selective edits and cold performance recovery."""

import json
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from tests.core.fixtures import FakeMusic, FakeSources, add_score, make_project
from tide.common import TideError, read_wav, sha256_file
from tide.core.build import build
from tide.core.pins import resolve_pin
from tide.core.ports import Doc, Native, Ports
from tide.core.revision import revision


def read(path: Path | str) -> Doc:
    return json.loads(Path(path).read_text())


class PulseMusic(FakeMusic):
    def music_layers(
        self,
        music: Doc,
        stems: dict[str, np.ndarray],
        initial: Doc,
        decisions: list[Doc],
        frames: int,
    ) -> dict[str, np.ndarray]:
        raise AssertionError("Revision must not mix the rendered stems")

    def render_stem(
        self, score: Doc, stem_id: str, read_source: Callable[[str], Native]
    ) -> np.ndarray:
        audio = super().render_stem(score, stem_id, read_source)
        tick = score["stems"][stem_id]["performances"][0]["tick"]
        audio[tick * 25] = 0.5
        return audio


@pytest.fixture
def ports(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Ports:
    def tone(cue: Doc, read_source: Callable[[str], Native]) -> np.ndarray:
        return np.full((cue["frames"], 2), cue["layers"][0]["hz"] / 1000, np.float32)

    monkeypatch.setattr(sys.modules["tide.core.build"], "render_cue", tone)
    make_project(
        tmp_path, scene={"music": {"score_id": "song", "section": "intro", "level": 0}}
    )
    add_score(tmp_path)
    path = tmp_path / "scores/song.json"
    score = read(path)
    pulse = score["stems"]["pulse"] = score["stems"].pop("keys")
    pulse["performances"][0]["tick"] = 12
    path.write_text(json.dumps(score))
    for name in ("gate_unlock", "wildlife"):
        event = dict(read(tmp_path / "events/footstep.json"), id=name)
        (tmp_path / f"events/{name}.json").write_text(json.dumps(event))
    return Ports(FakeSources({k * 64: {"frames": 100} for k in "ab"}), PulseMusic())


def duck(root: Path) -> None:
    path = root / "mix.json"
    mix = read(path)
    mix["profiles"]["B"] = [
        {
            "trigger": "gate_unlock",
            "bus": "music",
            "depth_db": -6,
            "attack_frames": 1,
            "hold_frames": 1,
            "release_frames": 1,
        }
    ]
    path.write_text(json.dumps(mix))


def test_diff_and_keep(tmp_path: Path, ports: Ports) -> None:
    out = tmp_path / "out"
    original = revision(tmp_path, out, "pin", "base", ports=ports)
    folder = Path(original["manifest"]).parent
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    duck(tmp_path)
    diff = revision(tmp_path, out, "diff", "base", ports=ports)
    assert diff["changes"]["changed"] == ["mix:music"]
    assert diff["affected_events"] == ["gate_unlock"]
    assert read(out / "revisions/base/diff.json")["changes"] == diff["changes"]
    cue = tmp_path / "cues/tone.json"
    data = read(cue)
    data["layers"][0]["hz"] = 880
    cue.write_text(json.dumps(data))
    for suffix in (2, 3):
        kept = revision(tmp_path, out, "keep", "base", ["mix:music"], ports=ports)
        assert kept["revision"] == f"base-{suffix}"
        view = resolve_pin(tmp_path, kept["revision"])
        assert view.docs["cue"]["tone"]["layers"][0]["hz"] == 440
        assert view.docs["mix"]["mix"] == read(tmp_path / "mix.json")
    assert before == {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    shutil.rmtree(tmp_path / ".tide/cache")
    result = build(tmp_path, out, "scene:replay", "base", ports=ports)
    assert read(result["bank"]) == read(out / "revisions/base/build/bank/bank.json")
    assert not result["cache"]["misses"]
    assert "tide.worker" not in sys.modules


def test_restore_one_bus(tmp_path: Path, ports: Ports) -> None:
    out = tmp_path / "out"
    revision(tmp_path, out, "pin", "partial", ["mix:music"], ports=ports)
    duck(tmp_path)
    path = tmp_path / "mix.json"
    mix = read(path)
    mix["buses"]["foley"]["gain_db"] = -3
    path.write_text(json.dumps(mix))
    before = {p: p.read_bytes() for p in tmp_path.glob("*s/*.json")}
    revision(tmp_path, out, "restore", "partial", ["mix:music"], ports=ports)
    mix["profiles"]["B"] = []
    assert read(path) == mix
    assert all(p.read_bytes() == v for p, v in before.items())
    with pytest.raises(TideError, match="PIN_CONFLICT"):
        revision(tmp_path, out, "restore", "partial", ["source:tone"], ports=ports)


def test_cold_pulse_restore(tmp_path: Path, ports: Ports) -> None:
    out = tmp_path / "out"
    revision(tmp_path, out, "pin", "base", ports=ports)
    view = resolve_pin(tmp_path, "base")
    key = view.manifest["refs"]["stem"]["song/pulse"]
    score_path = tmp_path / "scores/song.json"
    score = read(score_path)
    score["stems"]["pulse"]["performances"][0]["tick"] = 19
    score["seed"] += 1
    score_path.write_text(json.dumps(score))
    with pytest.raises(TideError, match="PIN_CONFLICT") as err:
        revision(tmp_path, out, "restore", "base", ["performance:pulse"], ports=ports)
    assert err.value.hint and read(score_path) == score
    score["seed"] -= 1
    score_path.write_text(json.dumps(score))
    shutil.rmtree(tmp_path / ".tide/cache")
    revision(tmp_path, out, "restore", "base", ["performance:pulse"], ports=ports)
    result = build(tmp_path, out, "scene:replay", ports=ports)
    bank = read(result["bank"])
    wav = out / "bank" / bank["assets"][key]["path"]
    assert sha256_file(wav) == key
    assert np.flatnonzero(read_wav(wav)[1][:, 0]).tolist() == [300]


def test_conflicts(tmp_path: Path, ports: Ports) -> None:
    out = tmp_path / "out"
    revision(tmp_path, out, "pin", "base", ports=ports)
    for action, name, items in [
        ("pin", "base", None),
        ("keep", "missing", ["mix:music"]),
        ("keep", "base", ["mix:music"]),
        ("keep", "base", ["source:unknown"]),
        ("keep", "base", []),
        ("restore", "base", None),
    ]:
        with pytest.raises(TideError, match="PIN_CONFLICT") as err:
            revision(tmp_path, out, action, name, items, ports=ports)
        assert err.value.hint


def test_event_timing_and_inventory(tmp_path: Path, ports: Ports) -> None:
    out = tmp_path / "out"
    revision(tmp_path, out, "pin", "base", ports=ports)
    path = tmp_path / "scenes/replay.json"
    scene = read(path)
    scene["actions"][0]["frame"] = 100
    path.write_text(json.dumps(scene))
    extra = tmp_path / "events/wildlife.json"
    extra.unlink()
    cue = dict(read(tmp_path / "cues/tone.json"), id="extra")
    (tmp_path / "cues/extra.json").write_text(json.dumps(cue))
    diff = revision(tmp_path, out, "diff", "base", ports=ports)
    assert diff["changes"]["added"] == ["source:extra"]
    assert diff["changes"]["removed"] == ["performance:wildlife"]
    assert diff["changes"]["changed"] == ["performance:footstep"]
    assert diff["affected_events"] == ["footstep", "wildlife"]
    revision(tmp_path, out, "restore", "base", ["performance:footstep"], ports=ports)
    assert read(path)["actions"][0]["frame"] == 0
    assert not extra.exists()


def test_keep_profile_and_restore_master(tmp_path: Path, ports: Ports) -> None:
    out = tmp_path / "out"
    revision(tmp_path, out, "pin", "base", ports=ports)
    duck(tmp_path)
    path = tmp_path / "scores/song.json"
    score = read(path)
    pulse = score["stems"]["pulse"]
    pulse["gain_db"] = -5
    pulse["performances"][0]["source_id"] = "a" * 64
    path.write_text(json.dumps(score))
    revision(tmp_path, out, "keep", "base", ["mix:profile:B"], ports=ports)
    assert resolve_pin(tmp_path, "base-2").docs["mix"]["mix"] == read(
        tmp_path / "mix.json"
    )
    revision(tmp_path, out, "restore", "base", ["source:" + "b" * 64], ports=ports)
    pulse["performances"][0]["source_id"] = "b" * 64
    assert read(path) == score


def test_keep_rejects_missing_event_dependency(tmp_path: Path, ports: Ports) -> None:
    out = tmp_path / "out"
    revision(tmp_path, out, "pin", "base", ports=ports)
    path = tmp_path / "scenes/replay.json"
    scene = read(path)
    scene["seed"] += 1
    path.write_text(json.dumps(scene))
    with pytest.raises(TideError, match="PIN_CONFLICT") as err:
        revision(tmp_path, out, "keep", "base", ["performance:footstep"], ports=ports)
    assert err.value.hint
    assert not (tmp_path / ".tide/pins/base-2").exists()
