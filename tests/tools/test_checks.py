"""Check reporting against on-disk bank, review and engine evidence."""

import json
from pathlib import Path

import numpy as np
import pytest
from fixtures import make_replay_review, pulse_stem, write_wave

from tide.common.hashing import sha256_file
from tide.review.checks import run_checks


def make_bank(root: Path, fault: str = "") -> Path:
    samples = pulse_stem(48000)
    if fault == "clip":
        samples[50:52] = 32767
    elif fault == "dc":
        samples += 900
    elif fault == "dc_warning":
        samples += 120
    elif fault == "click":
        samples[-1] = 6000
    elif fault == "warn":
        samples[10] = 31000
    wav = root / "tone.wav"
    write_wave(wav, samples)
    if fault == "rate":
        data = bytearray(wav.read_bytes())
        data[24:28] = (44100).to_bytes(4, "little")
        wav.write_bytes(data)
    digest = sha256_file(wav)
    key = "0" * 64 if fault == "key" else digest
    asset = {
        "path": wav.name,
        "sha256": "0" * 64 if fault == "hash" else digest,
        "frames": len(samples) + int(fault == "frames"),
    }
    cue = {
        "id": "bed",
        "asset_id": key,
        "loop": [0, 1 if fault == "bounds" else len(samples)],
    }
    bank = root / "bank.json"
    bank.write_text(
        json.dumps(
            {
                "version": 1,
                "use": "review",
                "assets": {key: asset},
                "cues": {"bed": cue},
                "scores": {},
                "scenes": {},
            }
        )
    )
    return bank


def check(
    bank: Path,
    review: Path | None = None,
    *,
    engine: Path | None = None,
    game_bank: Path | None = None,
) -> dict:
    result = run_checks(
        bank, bank.parent, review=review, engine=engine, game_bank=game_bank
    )
    path = bank.parent / "check/report.json"
    assert result["report"] == str(path)
    report = json.loads(path.read_bytes())
    assert report["passed"] == result["passed"] and report["issues"] == result["issues"]
    for issue in result["issues"]:
        assert issue["file"] and len(issue["range"]) == 2
        assert {"threshold", "unit", "value", "message"} <= issue.keys()
    if result["diagnostics"]:
        assert Path(result["diagnostics"]).is_file()
    return report


def test_dc_warning_does_not_fail_check(tmp_path: Path) -> None:
    report = check(make_bank(tmp_path, "dc_warning"))
    assert report["passed"] and not report["issues"]
    assert [w["code"] for w in report["warnings"]] == ["DC_OFFSET_WARNING"] * 2


@pytest.mark.parametrize("fault", ["", "warn"])
def test_bank(tmp_path, fault):
    bank = make_bank(tmp_path, fault)
    report = check(bank)
    assert report["passed"] and report["engine"]["status"] == "OPEN"
    assert report["generated_for"]["bank_sha256"] == sha256_file(bank)
    assert report["measurements"]["loops"]["bed"]["ratio"] <= 6
    assert bool(report["warnings"]) == bool(fault)
    path = tmp_path / "check/report.json"
    data = path.read_bytes()
    check(bank)
    assert path.read_bytes() == data


@pytest.mark.parametrize(
    "fault,code",
    [
        ("hash", "ASSET_HASH"),
        ("key", "ASSET_HASH"),
        ("frames", "FORMAT_FRAME_COUNT"),
        ("rate", "FORMAT_SAMPLE_RATE"),
        ("clip", "CLIPPING"),
        ("clip", "PEAK_LIMIT"),
        ("click", "LOOP_SEAM"),
        ("dc", "DC_OFFSET"),
        ("bounds", "BAD_LOOP"),
    ],
)
def test_asset(tmp_path, fault, code):
    report = check(make_bank(tmp_path, fault))
    assert not report["passed"]
    assert code in {i["code"] for i in report["issues"]}


def test_preview(tmp_path):
    bank = make_bank(tmp_path)
    profile = {"mix": "tone.wav", "layers": {"tone": "tone.wav"}}
    review = tmp_path / "review.json"
    doc = {
        "version": 1,
        "target": "cue:bed",
        "sample_rate": 48000,
        "frames": 48000,
        "profiles": {"A": profile, "B": profile},
    }
    review.write_text(json.dumps(doc))
    (tmp_path / "notes.json").write_text(
        json.dumps(
            {"version": 1, "notes": [{"kind": "critique"}, {"kind": "listener"}]}
        )
    )
    report = check(bank, review)
    assert report["passed"] and report["proof"] == "not applicable"
    assert report["listening_notes"] == {
        "count": 2,
        "kinds": {"critique": 1, "listener": 1},
    }
    assert (tmp_path / "diagnostics/diagnostics.json").exists()
    write_wave(tmp_path / "mix.wav", np.zeros((48000, 2)))
    profile["mix"] = "mix.wav"
    review.write_text(json.dumps(doc))
    assert check(bank, review)["issues"][0]["code"] == "LAYER_SUM_ERROR"
    doc["frames"] = 47999
    review.write_text(json.dumps(doc))
    codes = {i["code"] for i in check(bank, review)["issues"]}
    assert {"ALIGNMENT_FRAME_COUNT", "DIAGNOSTICS_FAILED"} <= codes


@pytest.mark.parametrize(
    "fault", ["valid", "duck", "short", "missing", "metadata", "metrics"]
)
def test_replay(tmp_path, fault):
    bank = make_bank(tmp_path)
    review = make_replay_review(
        tmp_path,
        frames=959999 if fault == "short" else 960000,
        duck_db=-4 if fault == "duck" else -5,
    )
    doc = json.loads(review.read_bytes())
    doc["target"] = "scene:replay"
    if fault == "missing":
        del doc["profiles"]["B"]["layers"]["pulse"]
        doc["target"] = "cue:bed"
        data = json.loads(bank.read_bytes())
        data["scenes"]["replay"] = {"trace": "traces/replay.json"}
        bank.write_text(json.dumps(data))
    if fault == "metadata":
        doc["frames"] = 959999
    if fault == "metrics":
        (tmp_path / "comparison.json").unlink()
    review.write_text(json.dumps(doc))
    report = check(bank, review)
    assert report["passed"] is (fault == "valid")
    assert report["proof"]["passed"] is report["passed"]
    if fault == "duck":
        assert any(i.get("id") == "envelope_score" for i in report["issues"])


def test_binding(tmp_path):
    bank = make_bank(tmp_path)
    engine = tmp_path / "engine.json"
    engine.write_text(json.dumps({"bank_sha256": sha256_file(bank)}))
    game = tmp_path / "game.json"
    game.write_text('{"use":"game"}')
    for supplied, code in [
        (None, "ENGINE_BANK_UNBOUND"),
        (bank, "ENGINE_BANK_UNBOUND"),
        (game, "ENGINE_BANK_HASH"),
    ]:
        report = check(bank, engine=engine, game_bank=supplied)
        assert not report["passed"] and code in {i["code"] for i in report["issues"]}


def test_invalid_bank(tmp_path):
    bank = make_bank(tmp_path)
    bank.write_text("{}")
    assert check(bank)["issues"][0]["code"] == "INVALID_DOCUMENT"


def test_no_review_for_replay(tmp_path):
    bank = make_bank(tmp_path)
    data = json.loads(bank.read_bytes())
    data["scenes"]["replay"] = {"trace": "traces/replay.json"}
    bank.write_text(json.dumps(data))
    report = check(bank)
    assert not report["passed"] and not report["proof"]["passed"]
    assert report["issues"][0]["code"] == "EVIDENCE_MISSING"


def test_unreadable_asset(tmp_path):
    bank = make_bank(tmp_path)
    (tmp_path / "tone.wav").unlink()
    report = check(bank)
    assert not report["passed"]
    assert "IO_ERROR" in {issue["code"] for issue in report["issues"]}


def test_malformed_scene_trace(tmp_path):
    bank = make_bank(tmp_path)
    data = json.loads(bank.read_bytes())
    data["scenes"]["replay"] = {"trace": None}
    bank.write_text(json.dumps(data))
    review = tmp_path / "review.json"
    review.write_text('{"target":"scene:replay"}')
    report = check(bank, review)
    assert not report["passed"] and not report["proof"]["passed"]
    assert "EVIDENCE_MISSING" in {issue["code"] for issue in report["issues"]}
