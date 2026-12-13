"""Synthetic coverage for independent release evidence checkers."""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
import os
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from scripts.evidence.ac6 import prove
from scripts.evidence.engine import verify as verify_engine
from scripts.evidence.exports import demonstrate
from scripts.evidence.hashes import verify_bank_hashes, verify_tree
from tide.common import read_wav, sha256_file, write_wav
from tide.release import export_bank

LAYERS = ("score", "pulse", "ambience", "steps", "gate")
FRAMES = 960_000
START = 480_000
END = 534_720


def _write_json(path: Path, value: object) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_pcm(path: Path, pcm: np.ndarray) -> None:
    write_wav(path, np.asarray(pcm, dtype=np.float64) / 32768.0)


def _load_pcm(path: Path) -> np.ndarray:
    _, audio = read_wav(path)
    return np.rint(audio.astype(np.float64) * 32768.0).astype(np.int32)


def _duck(pcm: np.ndarray, depth_db: float = -5.0) -> np.ndarray:
    frames = pcm.shape[0]
    position = np.arange(frames, dtype=np.float64)
    db = np.zeros(frames, dtype=np.float64)
    attack_end = START + 1_680
    hold_end = START + 20_640
    release_end = START + 54_720
    attack = (position >= START) & (position < attack_end)
    hold = (position >= attack_end) & (position < hold_end)
    release = (position >= hold_end) & (position < release_end)
    db[attack] = depth_db * (position[attack] - START) / 1_680
    db[hold] = depth_db
    db[release] = depth_db * (1.0 - (position[release] - hold_end) / 34_080)
    return np.rint(pcm.astype(np.float64) * (10.0 ** (db / 20.0))[:, None]).astype(
        np.int32
    )


def _make_review(root: Path) -> Path:
    review_dir = root / "review"
    trace_dir = root / "bank" / "traces"
    review_dir.mkdir(parents=True)
    trace_dir.mkdir(parents=True)
    frames = np.arange(FRAMES, dtype=np.float64)

    score = np.column_stack(
        (
            np.rint(900 * np.sin(2 * np.pi * 220 * frames / 48_000)),
            np.rint(700 * np.sin(2 * np.pi * 330 * frames / 48_000)),
        )
    ).astype(np.int32)
    pulse = np.zeros((FRAMES, 2), dtype=np.int32)
    pulse[360_000:720_000] = (1200, -900)
    fade_frames = 12_000
    fade = np.linspace(1.0, 0.0, fade_frames, endpoint=True)
    pulse[720_000 : 720_000 + fade_frames] = np.rint(
        np.asarray((1200, -900), dtype=np.float64)[None, :] * fade[:, None]
    ).astype(np.int32)
    ambience = np.full((FRAMES, 2), (160, -120), dtype=np.int32)
    steps = np.zeros((FRAMES, 2), dtype=np.int32)
    steps[::24_000] = (350, -350)
    gate = np.zeros((FRAMES, 2), dtype=np.int32)
    gate[START : START + 48_000] = (500, 250)

    pcm_a = {
        "score": score,
        "pulse": pulse,
        "ambience": ambience,
        "steps": steps,
        "gate": gate,
    }
    pcm_b = {
        "score": _duck(score),
        "pulse": _duck(pulse),
        "ambience": ambience,
        "steps": steps,
        "gate": gate,
    }
    profiles: dict[str, dict[str, Any]] = {"A": {"layers": {}}, "B": {"layers": {}}}
    for profile, layer_pcm in (("A", pcm_a), ("B", pcm_b)):
        for layer, pcm in layer_pcm.items():
            if profile == "B" and layer in {"ambience", "steps", "gate"}:
                path = review_dir / f"A_{layer}.wav"
            else:
                path = review_dir / f"{profile}_{layer}.wav"
                _write_pcm(path, pcm)
            profiles[profile]["layers"][layer] = path.name
        mix = np.zeros((FRAMES, 2), dtype=np.int32)
        for layer in LAYERS:
            mix += layer_pcm[layer]
        mix_path = review_dir / f"{profile}_mix.wav"
        _write_pcm(mix_path, mix)
        profiles[profile]["mix"] = mix_path.name

    trace = {
        "version": 1,
        "scene_id": "replay",
        "sample_rate": 48_000,
        "frames": FRAMES,
        "seed": 3,
        "listener": [0, 0, 0],
        "emitters": {"player": [0, 0, 0]},
        "actions": [],
        "decisions": [
            {
                "kind": "level",
                "request_frame": 330_240,
                "due_frame": 360_000,
                "value": 1,
                "status": "applied",
                "resolved_frame": 360_000,
                "fade_frames": 0,
            },
            {
                "kind": "level",
                "request_frame": 700_800,
                "due_frame": 720_000,
                "value": 0,
                "status": "applied",
                "resolved_frame": 720_000,
                "fade_frames": fade_frames,
            },
        ],
        "plays": [
            {
                "frame": START,
                "event_id": "gate_unlock",
                "emitter": "player",
                "layer": "gate",
                "params": {},
                "status": "played",
                "take_id": "gate_take",
            }
        ],
        "markers": [],
        "expected": [],
    }
    _write_json(trace_dir / "replay.json", trace)
    review = {
        "version": 1,
        "target": "scene:replay",
        "sample_rate": 48_000,
        "frames": FRAMES,
        "markers": [],
        "profiles": profiles,
        "metrics": "comparison.json",
    }
    _write_json(review_dir / "review.json", review)
    _refresh_metrics(root)
    return review_dir / "review.json"


def _refresh_metrics(root: Path) -> None:
    review_path = root / "review" / "review.json"
    review = _load_json(review_path)
    hashes: dict[str, dict[str, str]] = {}
    mixes: dict[str, np.ndarray] = {}
    for profile in ("A", "B"):
        layer_paths = review["profiles"][profile]["layers"]
        hashes[profile] = {
            layer: sha256_file(review_path.parent / layer_paths[layer])
            for layer in LAYERS
        }
        mixes[profile] = _load_pcm(
            review_path.parent / review["profiles"][profile]["mix"]
        )
    diff = mixes["A"] != mixes["B"]
    diff_frames = np.flatnonzero(np.any(diff, axis=1))
    outside = np.ones(diff.shape[0], dtype=bool)
    outside[START:END] = False
    peak = max(int(np.max(np.abs(mixes["A"]))), int(np.max(np.abs(mixes["B"]))))
    metrics = {
        "version": 1,
        "sample_rate": 48_000,
        "frames": FRAMES,
        "layer_sha256": hashes,
        "max_outside_delta": float(
            np.max(np.abs(mixes["A"][outside] - mixes["B"][outside])) / 32768
        ),
        "unequal_inside": int(np.count_nonzero(diff[START:END])),
        "unequal_outside": int(np.count_nonzero(diff[outside])),
        "first_diff_frame": int(diff_frames[0]) if diff_frames.size else None,
        "last_diff_frame": int(diff_frames[-1]) if diff_frames.size else None,
        "gain": {
            "points": [{"frame": START + 1_680, "db": -5.0}],
            "hold_frames": 18_960,
            "release_frames": 34_080,
        },
        "peak": peak,
        "tail": {"summary": "none"},
    }
    _write_json(review_path.parent / review["metrics"], metrics)


def _rebuild_mixes(review_path: Path) -> None:
    review = _load_json(review_path)
    for profile in ("A", "B"):
        layers = review["profiles"][profile]["layers"]
        mix = np.zeros((FRAMES, 2), dtype=np.int32)
        for layer in LAYERS:
            mix += _load_pcm(review_path.parent / layers[layer])
        path = review_path.parent / f"{profile}_rebuilt_mix.wav"
        _write_pcm(path, mix)
        review["profiles"][profile]["mix"] = path.name
    _write_json(review_path, review)


@pytest.fixture(scope="module")
def proof_review(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _make_review(tmp_path_factory.mktemp("proof") / "out")


def _case_copy(source_review: Path, tmp_path: Path) -> Path:
    source_root = source_review.parent.parent
    target_root = tmp_path / "out"
    shutil.copytree(source_root, target_root, copy_function=os.link)
    return target_root / "review" / "review.json"


def _check(result: dict[str, Any], name: str) -> dict[str, Any]:
    return next(check for check in result["checks"] if check["name"] == name)


def test_ac6_proves_fixed_review(proof_review: Path, tmp_path: Path) -> None:
    result = prove(_case_copy(proof_review, tmp_path))
    assert result["status"] == "verified", result


def test_ac6_detects_changed_steps_outside_window(
    proof_review: Path, tmp_path: Path
) -> None:
    review_path = _case_copy(proof_review, tmp_path)
    review = _load_json(review_path)
    changed = _load_pcm(review_path.parent / review["profiles"]["A"]["layers"]["steps"])
    changed[500, 0] += 1
    bad_path = review_path.parent / "B_steps_bad.wav"
    _write_pcm(bad_path, changed)
    review["profiles"]["B"]["layers"]["steps"] = bad_path.name
    _write_json(review_path, review)
    _refresh_metrics(review_path.parent.parent)
    result = prove(review_path)
    assert not _check(result, "untouched_layers_identical")["ok"]


def test_ac6_detects_three_db_duck(proof_review: Path, tmp_path: Path) -> None:
    review_path = _case_copy(proof_review, tmp_path)
    review = _load_json(review_path)
    for layer in ("score", "pulse"):
        source = _load_pcm(
            review_path.parent / review["profiles"]["A"]["layers"][layer]
        )
        target = _duck(source, -3.0)
        path = review_path.parent / f"B_{layer}_three_db.wav"
        _write_pcm(path, target)
        review["profiles"]["B"]["layers"][layer] = path.name
    _write_json(review_path, review)
    _rebuild_mixes(review_path)
    _refresh_metrics(review_path.parent.parent)
    result = prove(review_path)
    assert not _check(result, "duck_gain_envelope")["ok"]


def test_ac6_detects_off_by_one_window_end(proof_review: Path, tmp_path: Path) -> None:
    review_path = _case_copy(proof_review, tmp_path)
    review = _load_json(review_path)
    score = _load_pcm(review_path.parent / review["profiles"]["B"]["layers"]["score"])
    score[END, 0] += 10
    path = review_path.parent / "B_score_bad_end.wav"
    _write_pcm(path, score)
    review["profiles"]["B"]["layers"]["score"] = path.name
    _write_json(review_path, review)
    _rebuild_mixes(review_path)
    _refresh_metrics(review_path.parent.parent)
    result = prove(review_path)
    assert not _check(result, "mix_difference_window")["ok"]


def test_ac6_detects_wrong_wav_length(proof_review: Path, tmp_path: Path) -> None:
    review_path = _case_copy(proof_review, tmp_path)
    review = _load_json(review_path)
    source = _load_pcm(review_path.parent / review["profiles"]["A"]["layers"]["score"])
    short = review_path.parent / "short_score.wav"
    _write_pcm(short, source[:-1])
    review["profiles"]["A"]["layers"]["score"] = short.name
    _write_json(review_path, review)
    _refresh_metrics(review_path.parent.parent)
    result = prove(review_path)
    assert not _check(result, "wav_format_and_length")["ok"]


def test_ac6_detects_mix_not_equal_to_layers(
    proof_review: Path, tmp_path: Path
) -> None:
    review_path = _case_copy(proof_review, tmp_path)
    review = _load_json(review_path)
    mix = _load_pcm(review_path.parent / review["profiles"]["A"]["mix"])
    mix[123, 0] += 20
    path = review_path.parent / "A_mix_bad.wav"
    _write_pcm(path, mix)
    review["profiles"]["A"]["mix"] = path.name
    _write_json(review_path, review)
    _refresh_metrics(review_path.parent.parent)
    result = prove(review_path)
    assert not _check(result, "mix_equals_layer_sum")["ok"]


def test_ac6_detects_pulse_before_level_entry(
    proof_review: Path, tmp_path: Path
) -> None:
    review_path = _case_copy(proof_review, tmp_path)
    review = _load_json(review_path)
    pulse = _load_pcm(review_path.parent / review["profiles"]["A"]["layers"]["pulse"])
    pulse[100, 0] = 50
    path = review_path.parent / "A_pulse_bad_entry.wav"
    _write_pcm(path, pulse)
    review["profiles"]["A"]["layers"]["pulse"] = path.name
    _write_json(review_path, review)
    _refresh_metrics(review_path.parent.parent)
    result = prove(review_path)
    assert not _check(result, "pulse_level_lifecycle")["ok"]


@pytest.mark.parametrize("failure", ["missing_comparison_field", "hash_mismatch"])
def test_ac6_detects_missing_comparison_evidence_or_bad_hash(
    proof_review: Path, tmp_path: Path, failure: str
) -> None:
    review_path = _case_copy(proof_review, tmp_path)
    metrics_path = review_path.parent / "comparison.json"
    metrics = _load_json(metrics_path)
    if failure == "missing_comparison_field":
        del metrics["unequal_inside"]
    else:
        metrics["layer_sha256"]["A"]["score"] = "0" * 64
    _write_json(metrics_path, metrics)
    result = prove(review_path)
    check = (
        "mix_difference_window"
        if failure == "missing_comparison_field"
        else "layer_sha256"
    )
    assert not _check(result, check)["ok"]


def _engine_fixture(tmp_path: Path) -> tuple[Path, Path, dict[str, Any]]:
    game_bank = tmp_path / "game-bank.json"
    game_bank.write_text('{"use":"game"}\n', encoding="utf-8")
    document: dict[str, Any] = {
        "version": 1,
        "engine": "godot",
        "driver": "Dummy",
        "sample_rate": 48_000,
        "bank_sha256": sha256_file(game_bank),
        "clock": {
            "source": "monotonic sampled clock",
            "label": "Godot Dummy driver measurement",
        },
        "observations": [
            {
                "case": "level",
                "op": "transition",
                "wall_us": 100.0,
                "frame": 12,
                "measured": True,
                "request_frame": 10,
                "due_frame": 12,
                "observed_frame": 12,
                "error_frames": 0,
            },
            {
                "case": "scheduler",
                "op": "transition",
                "wall_us": 50.0,
                "frame": 20,
                "due_frame": 20,
            },
            {
                "case": "voice-cap",
                "op": "play",
                "wall_us": 5.0,
                "frame": 30,
                "take_id": "take-1",
                "status": "played",
                "voices": 2,
                "cap": 4,
            },
        ],
        "summary": {
            "worst_error_frames": 0,
            "peak_voices": 2,
            "misses": 0,
            "tolerance_frames": 2,
        },
    }
    engine_json = tmp_path / "engine.json"
    _write_json(engine_json, document)
    return engine_json, game_bank, document


def test_engine_accepts_zero_error_and_labelled_dummy(tmp_path: Path) -> None:
    engine_json, game_bank, _ = _engine_fixture(tmp_path)
    result = verify_engine(engine_json, game_bank)
    assert result["status"] == "verified", result


@pytest.mark.parametrize(
    "failure",
    ["review_bank_hash", "missing_clock_label", "error_mismatch", "worst_mismatch"],
)
def test_engine_rejects_invalid_evidence(tmp_path: Path, failure: str) -> None:
    engine_json, game_bank, document = _engine_fixture(tmp_path)
    if failure == "review_bank_hash":
        document["bank_sha256"] = hashlib.sha256(b"review bank").hexdigest()
    elif failure == "missing_clock_label":
        document["clock"].pop("label")
    elif failure == "error_mismatch":
        document["observations"][0]["error_frames"] = 1
    elif failure == "worst_mismatch":
        document["summary"]["worst_error_frames"] = 1
    _write_json(engine_json, document)
    result = verify_engine(engine_json, game_bank)
    assert result["status"] == "failed"


def _hash_tree(root: Path) -> tuple[Path, Path]:
    (root / "audio").mkdir(parents=True)
    (root / "traces").mkdir()
    (root / "audio" / "asset.wav").write_bytes(b"asset bytes")
    trace_bytes = b'{"version":1}\n'
    (root / "traces" / "replay.json").write_bytes(trace_bytes)
    trace_hash = hashlib.sha256(trace_bytes).hexdigest()
    asset_hash = sha256_file(root / "audio" / "asset.wav")
    bank = {
        "version": 1,
        "assets": {asset_hash: {"path": "audio/asset.wav", "sha256": asset_hash}},
        "scenes": {
            "replay": {"trace": "traces/replay.json", "trace_sha256": trace_hash}
        },
    }
    bank_path = root / "bank.json"
    _write_json(bank_path, bank)
    files = {
        path.relative_to(root).as_posix(): sha256_file(path)
        for path in root.rglob("*")
        if path.is_file()
    }
    manifest = root.parent / "manifest.json"
    _write_json(manifest, {"version": 1, "files": files})
    return bank_path, manifest


def test_hashes_verify_manifest_and_bank_tree(tmp_path: Path) -> None:
    root = tmp_path / "tree"
    root.mkdir()
    bank, manifest = _hash_tree(root)
    assert verify_bank_hashes(bank)["status"] == "verified"
    assert verify_tree(root, manifest)["status"] == "verified"


def test_hashes_detect_manifest_mismatch_and_unlisted_file(tmp_path: Path) -> None:
    root = tmp_path / "tree"
    root.mkdir()
    _, manifest = _hash_tree(root)
    (root / "extra.bin").write_bytes(b"not in manifest")
    result = verify_tree(root, manifest)
    assert result["status"] == "failed"
    assert not _check(result, "manifest_file_set")["ok"]


def test_hashes_reject_parent_paths(tmp_path: Path) -> None:
    root = tmp_path / "tree"
    root.mkdir()
    _, manifest = _hash_tree(root)
    document = _load_json(manifest)
    document["files"]["../outside"] = "0" * 64
    _write_json(manifest, document)
    result = verify_tree(root, manifest)
    assert not _check(result, "manifest_paths")["ok"]


def _export_is_stub() -> bool:
    tree = ast.parse(inspect.getsource(export_bank))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Raise):
            continue
        exception = node.exc
        if isinstance(exception, ast.Name) and exception.id == "NotImplementedError":
            return True
        if (
            isinstance(exception, ast.Call)
            and isinstance(exception.func, ast.Name)
            and exception.func.id == "NotImplementedError"
        ):
            return True
    return False


def test_exports_demonstrate_bankfx_scenarios(tmp_path: Path) -> None:
    if _export_is_stub():
        pytest.skip("OPEN: export_bank not merged")
    from tests.release.bankfx import BankBuilder

    builder = BankBuilder(tmp_path / "review")
    source = builder.source("source")
    first = builder.asset("first", sources=[source])
    second = builder.asset("second")
    builder.cue("first_cue", first)
    builder.cue("second_cue", second)
    builder.event("first_event", ["first_cue"])
    builder.event("second_event", ["second_cue"])
    bank = builder.write()
    result = demonstrate(bank, tmp_path / "work")
    assert result["status"] == "verified", result
