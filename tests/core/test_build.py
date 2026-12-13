"""Public build behavior across edits, cache loss and approved revisions."""

import json
import shutil
import sys
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from tests.core.fixtures import (
    FakeSources,
    add_score,
    fake_ports,
    make_project,
)
from tide.common import TideError, read_wav, sha256_file
from tide.core.build import build
from tide.core.pins import PinView, save_pin
from tide.core.ports import Doc, Ports
from tide.core.project import load_project
from tide.core.validate import ValidationFailed


@pytest.fixture(autouse=True)
def renderer(monkeypatch: pytest.MonkeyPatch) -> None:
    if find_spec("tide.core.cue_render") is None:

        def fake(cue: Doc, read_source: Any) -> np.ndarray:
            return np.full(
                (cue["frames"], 2), cue["layers"][0]["hz"] / 1000, np.float32
            )

        monkeypatch.setattr(sys.modules["tide.core.build"], "render_cue", fake)


def read(path: str | Path) -> Doc:
    return json.loads(Path(path).read_text())


def test_rebuild(tmp_path: Path) -> None:
    root = make_project(tmp_path)
    out = root / "out"

    def run() -> Doc:
        return build(root, out, "scene:replay", ports=fake_ports())

    cold = run()
    original = Path(cold["bank"]).read_bytes()
    bank = json.loads(original)
    assert not cold["affected_events"] and not cold["cache"]["hits"]
    for take in bank["events"]["footstep"]["takes"]:
        asset_id = bank["cues"][take["cue_id"]]["asset_id"]
        asset = bank["assets"][asset_id]
        wav = out / "bank" / asset["path"]
        assert sha256_file(wav) == asset_id
        rate, audio = read_wav(wav)
        assert rate == 48000 and audio.shape == (4800, 2)
        assert asset["lineage"][0]["rights"]["pack"] == "allow"
    assert run()["cache"]["misses"] == 0
    assert Path(cold["bank"]).read_bytes() == original
    shutil.rmtree(root / ".tide/cache")
    assert Path(run()["bank"]).read_bytes() == original
    mix = read(root / "mix.json")
    for depth in (-6, -10):
        mix["profiles"]["B"] = [
            {
                "trigger": "footstep",
                "bus": "music",
                "depth_db": depth,
                "attack_frames": 1,
                "hold_frames": 1,
                "release_frames": 1,
            }
        ]
        (root / "mix.json").write_text(json.dumps(mix))
        edited = run()
        assert not edited["cache"]["misses"]
        assert (
            sha256_file(Path(edited["trace"]))
            == bank["scenes"]["replay"]["trace_sha256"]
        )
    cue = read(root / "cues/tone.json")
    cue["layers"][0]["hz"] = 500
    (root / "cues/tone.json").write_text(json.dumps(cue))
    result = run()
    assert result["affected_events"] == ["footstep"]
    assert result["cache"]["by_stage"]["cue"]["misses"] == 1
    (root / "events/footstep.json").write_text("bad")
    single = build(root, out, "cue:tone", ports=fake_ports())
    assert not read(single["bank"])["mix"]["profiles"]["B"]


def test_stems_and_ancestors(tmp_path: Path) -> None:
    root = make_project(tmp_path)
    add_score(root)
    file = root / "scores/song.json"
    score = read(file)
    score["stems"]["second"] = score["stems"]["keys"].copy()
    file.write_text(json.dumps(score))
    with pytest.raises(ValidationFailed, match="MISSING_SOURCE") as exc:
        build(root, root / "out", "score:song", ports=fake_ports())
    assert exc.value.hint
    records: Doc = {
        k * 64: {
            "frames": 100,
            "parents": [],
            "provenance": {"rights": {"game": "allow", "pack": "deny"}},
        }
        for k in "abc"
    }
    records["b" * 64]["parents"] = ["c" * 64]

    def run() -> Doc:
        return build(
            root,
            root / "out",
            "score:song",
            ports=Ports(FakeSources(records), fake_ports().music),
        )

    result = run()
    bank = read(result["bank"])
    assert set(bank["sources"]) == set(records)
    stem = bank["scores"]["song"]["stems"]["keys"]
    asset = bank["assets"][stem["asset_id"]]
    assert asset["source_ids"] == ["b" * 64] and len(asset["lineage"]) == 2
    assert asset["lineage"][0]["rights"]["pack"] == "deny"
    score["stems"]["second"]["gain_db"] = -2
    file.write_text(json.dumps(score))
    assert run()["cache"]["by_stage"]["stem"] == {"hits": 1, "misses": 1}
    score["sections"][0]["loop"] = False
    file.write_text(json.dumps(score))
    assert run()["cache"]["by_stage"]["stem"]["misses"] == 2


def test_pinned_rebuild(tmp_path: Path) -> None:
    root = make_project(tmp_path)
    result = build(root, root / "original", "scene:replay", ports=fake_ports())
    bank = read(result["bank"])
    key = bank["cues"]["tone"]["asset_id"]
    audio = {
        key: (Path(result["bank"]).parent / bank["assets"][key]["path"]).read_bytes()
    }
    manifest: Doc = {
        "all": True,
        "target": "scene:replay",
        "categories": {"source": {"tone": {"hash": key}}},
        "refs": {"cue": {"tone": key}},
    }
    save_pin(
        root,
        "approved",
        PinView(
            manifest, load_project(root).docs, audio, {"replay": read(result["trace"])}
        ),
    )
    make_project(root, cue={"seed": 5}, scene={"actions": []})
    shutil.rmtree(root / ".tide/cache")
    pinned = build(root, root / "new", "scene:replay", "approved", ports=fake_ports())
    assert bank == read(pinned["bank"])
    assert read(result["trace"]) == read(pinned["trace"])
    assert read(pinned["build"])["pin"]["name"] == "approved"
    with pytest.raises(TideError, match="PIN_CONFLICT"):
        build(root, root / "new", "scene:replay", "missing", ports=fake_ports())


def test_selective_performance_and_mix(tmp_path: Path) -> None:
    root = make_project(tmp_path)
    original = build(root, root / "original", "scene:replay", ports=fake_ports())
    trace = read(original["trace"])
    manifest: Doc = {
        "categories": {"performance": {"footstep": {}}, "mix": {"music": {}}},
        "refs": {},
    }
    save_pin(
        root,
        "steps",
        PinView(manifest, load_project(root).docs, traces={"replay": trace}),
    )
    mix = read(root / "mix.json")
    for name in ("music", "foley"):
        mix["buses"][name]["gain_db"] = -6
    (root / "mix.json").write_text(json.dumps(mix))
    scene = read(root / "scenes/replay.json")
    scene["actions"][0]["frame"] = 10
    scene["seed"] = 100
    (root / "scenes/replay.json").write_text(json.dumps(scene))
    pinned = build(root, root / "new", "scene:replay", "steps", ports=fake_ports())
    buses = read(pinned["bank"])["mix"]["buses"]
    assert buses["music"]["gain_db"] == 0
    assert buses["foley"]["gain_db"] == -6
    assert read(pinned["trace"])["plays"] == trace["plays"]


def test_stem_pin_and_composition_conflict(tmp_path: Path) -> None:
    root = make_project(tmp_path)
    add_score(root)
    records = {key * 64: {"frames": 100} for key in "ab"}
    ports = Ports(FakeSources(records), fake_ports().music)
    original = build(root, root / "original", "score:song", ports=ports)
    bank = read(original["bank"])
    key = bank["scores"]["song"]["stems"]["keys"]["asset_id"]
    audio = {
        key: (Path(original["bank"]).parent / bank["assets"][key]["path"]).read_bytes()
    }
    manifest: Doc = {
        "categories": {"performance": {"song/keys": {}}},
        "refs": {"stem": {"song/keys": key}},
    }
    save_pin(root, "keys", PinView(manifest, load_project(root).docs, audio))
    file = root / "scores/song.json"
    score = read(file)
    score["stems"]["keys"]["gain_db"] = -3
    file.write_text(json.dumps(score))
    shutil.rmtree(root / ".tide/cache")
    pinned = build(root, root / "new", "score:song", "keys", ports=ports)
    assert read(pinned["bank"]) == bank
    assert pinned["cache"]["by_stage"]["stem"]["misses"] == 0
    score["seed"] += 1
    file.write_text(json.dumps(score))
    with pytest.raises(TideError, match="PIN_CONFLICT"):
        build(root, root / "new", "score:song", "keys", ports=ports)


def test_master_pin_preserves_source_slot(tmp_path: Path) -> None:
    root = make_project(tmp_path)
    add_score(root)
    records: Doc = {key * 64: {"frames": 100} for key in "abc"}
    ports = Ports(FakeSources(records), fake_ports().music)
    manifest: Doc = {
        "categories": {"source": {"b" * 64: {}}},
        "refs": {},
        "sources": records,
    }
    save_pin(root, "master", PinView(manifest, load_project(root).docs))
    file = root / "scores/song.json"
    score = read(file)
    score["stems"]["keys"]["performances"][0]["source_id"] = "c" * 64
    score["stems"]["keys"]["gain_db"] = -3
    file.write_text(json.dumps(score))
    result = build(root, root / "out", "score:song", "master", ports=ports)
    bank = read(result["bank"])
    stem = bank["scores"]["song"]["stems"]["keys"]
    assert stem["gain_db"] == -3
    assert bank["assets"][stem["asset_id"]]["source_ids"] == ["b" * 64]
