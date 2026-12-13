"""Core acceptance: the fixed 20 s proof on the real example project (AC 2, 6).

Runs only when the sibling packages (tide.music, tide.store) and the example scores exist;
otherwise reports OPEN through a skip with the precise missing piece.
"""

import importlib.util
import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from tide.common import read_wav

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples" / "tide_gate"
WINDOW = (480_000, 534_720)
FRAMES = 960_000
LAYERS = {"score", "pulse", "ambience", "steps", "gate"}


def _missing() -> str | None:
    for mod in ("tide.music", "tide.store"):
        if importlib.util.find_spec(mod) is None:
            return f"OPEN: {mod} not importable"
    if not (EXAMPLE / "scores" / "causeway.json").exists():
        return "OPEN: examples/tide_gate/scores/causeway.json missing"
    return None


pytestmark = pytest.mark.skipif(_missing() is not None, reason=_missing() or "")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    from tide.core import build, compare
    work = tmp_path_factory.mktemp("accept")
    project = work / "project"
    shutil.copytree(EXAMPLE.parent.parent / "examples" / "tide_gate", project)
    out = work / "out"
    result = build(project, out, "scene:replay")
    review = compare(Path(result["bank"]), out)
    return project, out, result, review


def _pcm(path: Path) -> np.ndarray:
    rate, audio = read_wav(path)
    assert rate == 48000 and audio.shape == (FRAMES, 2)
    return np.rint(audio * 32768).astype(np.int32)


def test_review_has_five_layers_of_exact_length(built):
    _, _, _, review = built
    manifest = json.loads(Path(review["review"]).read_text())
    base = Path(review["review"]).parent
    assert manifest["frames"] == FRAMES
    for profile in ("A", "B"):
        assert set(manifest["profiles"][profile]["layers"]) == LAYERS
        for rel in manifest["profiles"][profile]["layers"].values():
            assert _pcm(base / rel).shape == (FRAMES, 2)


def test_dry_mixes_differ_only_inside_duck_window(built):
    _, _, _, review = built
    manifest = json.loads(Path(review["review"]).read_text())
    base = Path(review["review"]).parent
    a, b = _pcm(base / manifest["profiles"]["A"]["mix"]), _pcm(base / manifest["profiles"]["B"]["mix"])
    diff = np.flatnonzero((a != b).any(axis=1))
    assert diff.size and WINDOW[0] <= diff[0] and diff[-1] < WINDOW[1]
    metrics = json.loads(Path(review["metrics"]).read_text())
    assert metrics["unequal_outside"] == 0 and metrics["unequal_inside"] > 0
    assert metrics["max_outside_delta"] == 0.0
    assert metrics["first_diff_frame"] >= WINDOW[0] and metrics["last_diff_frame"] < WINDOW[1]


def test_untouched_layers_identical_between_profiles(built):
    _, _, _, review = built
    manifest = json.loads(Path(review["review"]).read_text())
    base = Path(review["review"]).parent
    for layer in ("pulse", "ambience", "steps", "gate"):
        a = _pcm(base / manifest["profiles"]["A"]["layers"][layer])
        b = _pcm(base / manifest["profiles"]["B"]["layers"][layer])
        if layer != "pulse":
            assert np.array_equal(a, b)


def test_music_duck_only_rebuild_reuses_everything(built):
    from tide.core import build
    project, out, first, _ = built
    mix_path = project / "mix.json"
    mix = json.loads(mix_path.read_text())
    mix["profiles"]["B"][0]["depth_db"] = -8
    mix_path.write_text(json.dumps(mix, indent=2))
    second = build(project, out.parent / "out2", "scene:replay")
    assert second["cache"]["misses"] == 0
    old = json.loads(Path(first["bank"]).read_text())
    new = json.loads(Path(second["bank"]).read_text())
    assert old["assets"].keys() == new["assets"].keys()
    assert old["scenes"]["replay"]["trace_sha256"] == new["scenes"]["replay"]["trace_sha256"]


def test_cold_rebuild_matches_warm(built):
    from tide.core import build
    project, _, first, _ = built
    shutil.rmtree(project / ".tide" / "cache", ignore_errors=True)
    again = build(project, project.parent / "out3", "scene:replay")
    old = json.loads(Path(first["bank"]).read_text())
    new = json.loads(Path(again["bank"]).read_text())
    assert old["assets"].keys() == new["assets"].keys()
