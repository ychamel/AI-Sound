"""Exercise the fixed proof on decoded synthetic reviews and targeted faults."""

import json
from pathlib import Path

import numpy as np
import pytest
from fixtures import make_replay_review, pulse_stem, write_wave

from tide.review.proof import prove_duck
from tide.review.wavio import read_pcm16


def run(root: Path, **kwargs) -> dict:
    return prove_duck(root / "review.json", trace=root / "traces/replay.json", **kwargs)


def rejected(report: dict, check: str) -> None:
    assert not report["passed"]
    assert any(i["id"] == check and len(i["range"]) == 2 for i in report["issues"])


def test_rounding_and_decoded_counts(tmp_path):
    make_replay_review(tmp_path)
    report = run(tmp_path)
    assert report["passed"], report["issues"]
    checks = {c["id"] for c in report["checks"] if c["passed"]}
    assert checks >= {
        "wav_format",
        "mix_window",
        "same_steps",
        "same_gate",
        "same_ambience",
        "envelope_score",
        "envelope_pulse",
        "sum_A",
        "sum_B",
        "pulse_timing",
        "comparison",
    }
    evidence = report["evidence"]
    diff = (
        read_pcm16(tmp_path / "A.wav").samples != read_pcm16(tmp_path / "B.wav").samples
    )
    rows = np.flatnonzero(diff.any(axis=1))
    assert 480000 <= rows[0] == evidence["first_diff_frame"]
    assert evidence["last_diff_frame"] == rows[-1] < 534720
    assert evidence["unequal_inside"] == diff.sum() > 0
    assert evidence["unequal_outside"] == 0
    assert evidence["min_gain_db"] == pytest.approx(-5)
    assert evidence["measured_hold_db"] == pytest.approx(-5, abs=0.001)
    assert 0.5 < evidence["max_envelope_error_lsb"] <= 1
    assert evidence["release_evidence"] == "decoded silence after fade only"
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize(
    "mutation,check",
    [
        ({"duck_db": -3}, "envelope_score"),
        ({"leak": "steps"}, "same_steps"),
        ({"leak": "mix_outside"}, "mix_window"),
        ({"change": "steps_B"}, "same_steps"),
        ({"frames": 959999}, "wav_format"),
    ],
)
def test_mutations(tmp_path, mutation, check):
    make_replay_review(tmp_path, **mutation)
    rejected(run(tmp_path), check)


def test_ducked_a_mix_and_missing_layer(tmp_path):
    make_replay_review(tmp_path)
    (tmp_path / "A.wav").write_bytes((tmp_path / "B.wav").read_bytes())
    rejected(run(tmp_path), "sum_A")
    (tmp_path / "A_gate.wav").unlink()
    rejected(run(tmp_path), "wav_format")


def test_metrics_are_cross_checked(tmp_path):
    make_replay_review(tmp_path)
    path = tmp_path / "comparison.json"
    metrics = json.loads(path.read_text())
    del metrics["layer_sha256"]["A"]["gate"]
    metrics["first_diff_frame"] += 1
    path.write_text(json.dumps(metrics))
    report = run(tmp_path)
    rejected(report, "comparison")
    assert {i["code"] for i in report["issues"]} == {
        "EVIDENCE_MISSING",
        "COMPARISON_MISMATCH",
    }


def test_trace_required_by_default(tmp_path):
    review = make_replay_review(tmp_path, with_trace=False)
    report = prove_duck(review)
    rejected(report, "pulse_timing")
    audio = prove_duck(review, require_trace=False)
    assert audio["passed"]
    assert (
        next(c for c in audio["checks"] if c["id"] == "pulse_timing")["status"]
        == "unverified"
    )


def test_decision_frame_and_status(tmp_path):
    make_replay_review(tmp_path)
    trace = tmp_path / "traces/replay.json"
    data = json.loads(trace.read_text())
    data["decisions"][0]["resolved_frame"] += 1
    data["decisions"][1]["status"] = "cancelled"
    trace.write_text(json.dumps(data))
    rejected(run(tmp_path), "pulse_timing")


def make_pulse_bank(root: Path, scale: float = 1.0) -> Path:
    """Back the fixture's post-gain pulse with a louder, dry bank stem."""
    stem = root / "pulse.wav"
    dry = pulse_stem(960000) * 10 ** (15 / 20)
    key = write_wave(stem, np.rint(scale * dry))
    pulse = {"asset_id": key, "bus": "music", "gain_db": -6}
    buses = {
        "music": {"gain_db": -7, "parent": "master"},
        "master": {"gain_db": -2, "parent": None},
    }
    bank = root / "bank.json"
    bank.write_text(
        json.dumps(
            {
                "assets": {key: {"path": stem.name, "sha256": key, "frames": 960000}},
                "scores": {"coast": {"stems": {"pulse": pulse}}},
                "mix": {"buses": buses},
            }
        )
    )
    return bank


def test_bank_release(tmp_path: Path) -> None:
    make_replay_review(tmp_path)
    for scale in (1, 0):
        report = run(tmp_path, bank=make_pulse_bank(tmp_path, scale))
        if scale:
            assert report["passed"], report["issues"]
        else:
            rejected(report, "pulse_timing")


def test_wrong_bus_gain(tmp_path: Path) -> None:
    make_replay_review(tmp_path)
    bank = make_pulse_bank(tmp_path)
    data = json.loads(bank.read_text())
    data["mix"]["buses"]["music"]["gain_db"] += 1
    bank.write_text(json.dumps(data))
    report = run(tmp_path, bank=bank)
    rejected(report, "pulse_timing")
    issue = next(i for i in report["issues"] if i["id"] == "pulse_timing")
    assert issue["observed"]["max_error_lsb"] > 1.5


def test_pulse_silence_boundaries(tmp_path: Path) -> None:
    make_replay_review(tmp_path)
    path = tmp_path / "A_pulse.wav"
    samples = read_pcm16(path).samples.copy()
    for frame in (359999, 724800):
        samples[frame, 1] = 1
        write_wave(path, samples)
        rejected(run(tmp_path), "pulse_timing")
        samples[frame, 1] = 0
