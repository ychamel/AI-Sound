"""Exercise captured timing, voice counts and exported bank binding."""

import json
from pathlib import Path

import pytest

from tide.common.hashing import sha256_file
from tide.review.engine import check_engine


@pytest.fixture
def evidence(tmp_path: Path) -> tuple[Path, Path, dict]:
    bank = tmp_path / "game.json"
    bank.write_text('{"use":"game"}')
    common = {"case": "live", "frame": 100, "wall_us": 2500}
    transition = dict(
        **common,
        op="transition",
        measured=True,
        request_frame=10,
        due_frame=100,
        observed_frame=100,
        error_frames=0,
    )
    play = dict(
        **common,
        op="play",
        event_id="gate",
        emitter="door",
        take_id="one",
        status="played",
        voices=2,
        cap=2,
    )
    vector = dict(
        transition, kind="vector", case="math", observed_frame=300, error_frames=200
    )
    doc = {
        "version": 1,
        "engine": "Godot",
        "driver": "Dummy",
        "sample_rate": 48000,
        "bank_sha256": sha256_file(bank),
        "clock": {"source": "mix", "label": "Dummy output"},
        "observations": [transition, play, vector],
        "summary": {
            "worst_error_frames": 0,
            "peak_voices": 2,
            "misses": 0,
            "tolerance_frames": 48,
        },
    }
    return tmp_path / "engine.json", bank, doc


def test_zero_error_and_vectors(evidence):
    path, bank, doc = evidence
    doc["observations"].extend(
        [
            dict(doc["observations"][2], kind="level", measured=False),
            dict(doc["observations"][2], kind="level", vector=True),
        ]
    )
    path.write_text(json.dumps(doc))
    result = check_engine(path, bank)
    assert result["passed"] and result["status"] == "checked"
    assert result["summary"] == dict(
        doc["summary"], cases=1, transitions=1, plays=1, dummy_driver=True
    )


@pytest.mark.parametrize(
    "key,value,code",
    [
        ("driver", None, "ENGINE_FIELD"),
        ("sample_rate", 44100, "ENGINE_FIELD"),
        ("clock.source", " ", "ENGINE_FIELD"),
        ("clock.label", "", "ENGINE_FIELD"),
        ("clock.label", "real audio", "ENGINE_CLOCK_LABEL"),
        ("observations.0.wall_us", None, "ENGINE_FIELD"),
        ("observations.0.error_frames", 1, "ENGINE_ERROR_FRAMES"),
        ("observations.0.measured", False, "ENGINE_NO_MEASUREMENTS"),
        ("observations.1.cap", 1, "ENGINE_VOICE_CAP"),
        ("observations.1.voices", True, "ENGINE_FIELD"),
        ("observations.1.take_id", None, "ENGINE_FIELD"),
        ("summary.peak_voices", 1, "ENGINE_SUMMARY"),
        ("summary.worst_error_frames", 1, "ENGINE_SUMMARY"),
        ("summary.misses", 1, "ENGINE_SUMMARY"),
        ("summary.tolerance_frames", -1, "ENGINE_FIELD"),
        ("bank_sha256", "0" * 64, "ENGINE_BANK_HASH"),
    ],
)
def test_fault(evidence, key, value, code):
    path, bank, doc = evidence
    *parts, field = key.split(".")
    target = doc
    for part in parts:
        target = target[int(part) if part.isdigit() else part]
    if value is None:
        del target[field]
    else:
        target[field] = value
    path.write_text(json.dumps(doc))
    result = check_engine(path, bank)
    assert result["passed"] is False
    issue = next(i for i in result["issues"] if i["code"] == code)
    assert {"file", "range", "value", "threshold", "unit", "message"} <= issue.keys()


@pytest.mark.parametrize("delta", [-49, -48, 48, 49])
def test_tolerance(evidence, delta):
    path, bank, doc = evidence
    missed = abs(delta) > 48
    doc["observations"][0].update(observed_frame=100 + delta, error_frames=delta)
    doc["summary"].update(worst_error_frames=abs(delta), misses=int(missed))
    path.write_text(json.dumps(doc))
    result = check_engine(path, bank)
    assert result["passed"] is not missed
    assert [i["code"] for i in result["issues"]] == (
        ["ENGINE_TIMING"] if missed else []
    )


def test_invalid_json(evidence):
    path, bank, _ = evidence
    path.write_text("[")
    assert check_engine(path, bank)["issues"][0]["code"] == "ENGINE_FIELD"


def test_review_hash_alone_invalidates_valid_capture(evidence, tmp_path):
    path, game, doc = evidence
    review = tmp_path / "review-bank.json"
    review.write_text('{"use":"review"}')
    doc["bank_sha256"] = sha256_file(review)
    path.write_text(json.dumps(doc))
    for supplied, code in [
        (None, "ENGINE_BANK_UNBOUND"),
        (review, "ENGINE_BANK_UNBOUND"),
        (game, "ENGINE_BANK_HASH"),
    ]:
        result = check_engine(path, supplied)
        assert not result["passed"]
        assert [issue["code"] for issue in result["issues"]] == [code]
