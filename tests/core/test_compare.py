"""Check review artifacts against independently decoded bank and playback files."""

import json
import wave
from collections.abc import Callable
from importlib import import_module
from pathlib import Path

import numpy as np
import pytest

from tests.core.fixtures import FakeMusic, FakeSources, add_score, make_project
from tide.common import TideError, pcm16_bytes, read_wav, sha256_file, write_wav
from tide.core.build import build
from tide.core.compare import compare
from tide.core.ports import Doc, Native, Ports


class TestMusicPort(FakeMusic):
    def render_stem(
        self, score: Doc, stem_id: str, read_source: Callable[[str], Native]
    ) -> np.ndarray:
        return np.full((24000, 2), 0.125 if stem_id == "keys" else 0, np.float32)

    def music_layers(
        self,
        music: Doc,
        stems: dict[str, np.ndarray],
        initial: Doc,
        decisions: list[Doc],
        frames: int,
    ) -> dict[str, np.ndarray]:
        return {name: audio[:frames] for name, audio in stems.items()}


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Ports]:
    def render(cue: Doc, read_source: Callable[[str], Native]) -> np.ndarray:
        return np.full((cue["frames"], 2), 0.0625, np.float32)

    monkeypatch.setattr(import_module("tide.core.build"), "render_cue", render)
    rule = {
        "trigger": "footstep",
        "bus": "music",
        "depth_db": -5,
        "attack_frames": 1680,
        "hold_frames": 200,
        "release_frames": 500,
    }
    actions = [
        {
            "frame": i * 100,
            "op": "play",
            "emitter": "player",
            "layer": name,
            "event_id": "footstep",
        }
        for i, name in enumerate(("steps", "ambience", "gate"), 1)
    ]
    root = make_project(
        tmp_path,
        mix={"profiles": {"A": [], "B": [rule]}},
        event={"selection": "first", "gain_db": -3},
        scene={
            "music": {"score_id": "song", "section": "intro", "level": 0},
            "actions": actions,
            "markers": [{"frame": 300, "label": "gate"}],
        },
    )
    add_score(root)
    score = root / "scores/song.json"
    doc = json.loads(score.read_text())
    doc["stems"]["quiet"] = doc["stems"]["keys"]
    score.write_text(json.dumps(doc))
    return root, Ports(
        FakeSources({key * 64: {"frames": 100} for key in "ab"}), TestMusicPort()
    )


def test_scene(project: tuple[Path, Ports]) -> None:
    root, ports = project
    built = build(root, root, "scene:replay", ports=ports)
    paths = compare(Path(built["bank"]), root, ports=ports)
    base = root / "review"
    assert paths == {
        "review": str(base / "review.json"),
        "metrics": str(base / "comparison.json"),
    }
    review, metrics = (
        json.loads(Path(paths[k]).read_text()) for k in ("review", "metrics")
    )
    assert review["target"] == "scene:replay"
    assert review["metrics"] == "comparison.json"
    assert review["markers"] == [{"frame": 300, "label": "gate"}]
    assert metrics["silent_layers"] == ["quiet"]
    for report in (review, metrics):
        assert (report["version"], report["sample_rate"], report["frames"]) == (
            1,
            48000,
            9600,
        )
    mixes = {}
    for profile in ("A", "B"):
        row = review["profiles"][profile]
        assert row["mix"] == f"{profile}.wav"
        assert set(row["layers"]) == {"keys", "steps", "gate", "ambience"}
        for path in [row["mix"], *row["layers"].values()]:
            with wave.open(str(base / path)) as wav:
                assert wav.getparams()[:4] == (2, 2, 48000, 9600)
        total = np.zeros((9600, 2))
        for name, path in row["layers"].items():
            assert sha256_file(base / path) == metrics["layer_sha256"][profile][name]
            total += read_wav(base / path)[1]
        mixes[profile] = read_wav(base / row["mix"])[1]
        error = np.max(np.abs(total - mixes[profile])) * 32768
        assert metrics["layer_sum_max_lsb"][profile] == error <= 4
    assert metrics["pre_duck_sha256"]["A"] == metrics["pre_duck_sha256"]["B"]
    for name in row["layers"]:
        assert (
            metrics["layer_sha256"]["A"][name] == metrics["layer_sha256"]["B"][name]
        ) == (name != "keys")
    assert metrics["window"] == [100, 2680]
    assert metrics["max_outside_delta"] == metrics["unequal_outside"] == 0
    delta = mixes["A"] != mixes["B"]
    assert metrics["unequal_inside"] == np.count_nonzero(delta) > 0
    indices = np.flatnonzero(delta.any(axis=1))
    assert [metrics["first_diff_frame"], metrics["last_diff_frame"]] == [
        indices[0],
        indices[-1],
    ]
    assert 100 < indices[0] <= indices[-1] < 2680
    db = np.minimum.reduce(
        [
            np.interp(np.arange(9600) - start, [0, 1680, 1880, 2380], [0, -5, -5, 0])
            for start in (100, 200, 300)
        ]
    )
    assert metrics["gain_observations"][0]["db"] == pytest.approx(
        db[[100, 1780, 1980, 2480]]
    )
    music = read_wav(base / row["layers"]["keys"])[1]
    np.testing.assert_allclose(music[:, 0], 0.125 * 10 ** (db / 20), atol=0.5 / 32768)
    for profile in ("A", "B"):
        expected = 0.125 * (10 ** (db / 20) if profile == "B" else np.ones_like(db))
        expected = expected.astype(np.float32).astype(np.float64)
        for start in (100, 200, 300):
            expected[start : start + 4800] += np.float32(0.0625 * 10 ** (-3 / 20))
        assert pcm16_bytes(mixes[profile][:, 0]) == pcm16_bytes(
            expected.astype(np.float32)
        )


@pytest.mark.parametrize(
    ("target", "layers"),
    [
        ("cue:tone", {"tone"}),
        ("event:footstep", {"footstep"}),
        ("score:song", {"keys", "quiet"}),
    ],
)
def test_preview(project: tuple[Path, Ports], target: str, layers: set[str]) -> None:
    root, ports = project
    bank = build(root, root, target, ports=ports)["bank"]
    result = compare(Path(bank), root, ports=ports)
    profiles = json.loads(Path(result["review"]).read_text())["profiles"]
    assert set(profiles["A"]["layers"]) == layers
    assert profiles["A"]["layers"] == profiles["B"]["layers"]
    metrics = json.loads(Path(result["metrics"]).read_text())
    assert metrics["first_diff_frame"] is metrics["last_diff_frame"] is None
    assert metrics["unequal_inside"] == metrics["unequal_outside"] == 0


def test_trace_and_asset_identity(project: tuple[Path, Ports]) -> None:
    root, ports = project
    built = build(root, root, "scene:replay", ports=ports)
    bank = Path(built["bank"])
    explicit = root / "explicit.json"
    trace = json.loads(Path(built["trace"]).read_text())
    explicit.write_text(json.dumps(dict(trace, bank_sha256="old")))
    compare(bank, root, explicit, ports=ports)
    for key, value in [
        ("scene_id", "other"),
        ("frames", 1),
        ("asset_id", "0" * 64),
        ("cue_id", "other"),
        ("frame", -1),
    ]:
        changed = json.loads(Path(built["trace"]).read_text())
        (changed if key in changed else changed["plays"][0])[key] = value
        explicit.write_text(json.dumps(changed))
        with pytest.raises(TideError, match="CHECK_FAILED"):
            compare(bank, root, explicit, ports=ports)
    asset = bank.parent / "audio" / (trace["plays"][0]["asset_id"] + ".wav")
    asset.write_bytes(asset.read_bytes() + b"changed")
    with pytest.raises(TideError, match="CHECK_FAILED"):
        compare(bank, root, ports=ports)
    asset.unlink()
    with pytest.raises(TideError) as exc:
        compare(bank, root, ports=ports)
    assert asset.name in exc.value.path and exc.value.hint


@pytest.mark.parametrize("damaged", ["A.wav", "B.wav", "B_keys.wav"])
def test_reject_corrupt_playback(
    project: tuple[Path, Ports], monkeypatch: pytest.MonkeyPatch, damaged: str
) -> None:
    root, ports = project
    built = build(root, root, "scene:replay", ports=ports)

    def corrupt(path: Path, audio: np.ndarray) -> None:
        if path.name == damaged:
            audio = audio.copy()
            audio[1800] += (2 if damaged == "B_keys.wav" else 10) / 32768
        write_wav(path, audio)

    monkeypatch.setattr(import_module("tide.core.compare"), "write_wav", corrupt)
    with pytest.raises(TideError, match="CHECK_FAILED"):
        compare(Path(built["bank"]), root, ports=ports)


def test_score_preview_static_gain(project: tuple[Path, Ports]) -> None:
    root, ports = project
    score = root / "scores/song.json"
    doc = json.loads(score.read_text())
    doc["stems"]["keys"]["gain_db"] = -3
    score.write_text(json.dumps(doc))
    mix = root / "mix.json"
    doc = json.loads(mix.read_text())
    doc["buses"]["music"]["gain_db"] = -6
    mix.write_text(json.dumps(doc))
    built = build(root, root, "score:song", ports=ports)
    compare(Path(built["bank"]), root, ports=ports)
    for profile in ("A", "B"):
        audio = read_wav(root / "review" / f"{profile}.wav")[1]
        np.testing.assert_allclose(audio, 0.125 * 10 ** (-9 / 20), atol=0.5 / 32768)
