"""CPU checks for the generation benchmark's measurements, matrix and reports."""

import json
from pathlib import Path

import numpy as np
import pytest
from evaluate.bench_config import load_matrix
from evaluate.bench_generation import write_results
from evaluate.bench_metrics import measure_audio

CONFIG = (
    Path(__file__).resolve().parents[2] / "inference/evaluate/bench_generation.json"
)


def test_metrics_measure_tone_and_stereo_without_cancelling_channels() -> None:
    rate = 8192
    time = np.arange(rate) / rate
    tone = 0.25 * np.sin(2 * np.pi * 512 * time + np.pi / 4)
    metrics = measure_audio(np.column_stack((tone + 0.015, -tone - 0.02)), rate)

    assert metrics["peak"] == pytest.approx(0.27)
    assert metrics["rms_dbfs"] == pytest.approx(-15.01, abs=0.05)
    assert metrics["crest_db"] == pytest.approx(3.64, abs=0.05)
    assert metrics["dc_left"] == pytest.approx(0.015)
    assert metrics["dc_right"] == pytest.approx(-0.02)
    assert metrics["stereo_correlation"] == pytest.approx(-1)
    assert metrics["centroid_hz"] == pytest.approx(512)
    assert metrics["clipped_samples"] == 0
    assert metrics["silent"] is False


def test_metrics_count_silence_and_full_scale() -> None:
    samples = np.zeros((100, 2))
    samples[20:75] = (1, -1)
    metrics = measure_audio(samples, 100)
    assert metrics["clipped_samples"] == 110
    assert metrics["leading_silence_s"] == pytest.approx(0.2)
    assert metrics["trailing_silence_s"] == pytest.approx(0.25)
    assert metrics["silence_ratio"] == pytest.approx(0.45)

    silent = measure_audio(np.zeros_like(samples), 100)
    assert silent["silent"] is True
    assert silent["leading_silence_s"] == silent["trailing_silence_s"] == 1
    for metric in ("rms_dbfs", "crest_db", "centroid_hz", "stereo_correlation"):
        assert silent[metric] is None


def test_metrics_report_nonfinite_audio_without_inventing_measurements() -> None:
    metrics = measure_audio(np.array([[np.nan, 0], [np.inf, -np.inf]]), 44100)
    assert metrics["nan_samples"] == 1
    assert metrics["infinite_samples"] == 2
    assert metrics["peak"] is metrics["silent"] is None


def test_matrix_expansion_matches_case_order_and_conditioning() -> None:
    matrix = load_matrix(CONFIG)
    assert {take.precision for take in matrix.takes} == {"fp16", "fp32"}
    assert {take.seed for take in matrix.takes} == {47, 83, 109}
    assert {take.steps for take in matrix.takes} == {8, 25, 50}
    assert {take.sampler for take in matrix.takes} == {
        "euler",
        "pingpong",
        "dpmpp",
        "rk4",
    }
    fp16 = [take for take in matrix.takes if take.precision == "fp16"]
    assert fp16[0].id == "dry-base-47"
    assert fp16[0].duration_s == 2
    init = next(take for take in fp16 if take.case == "dry-init")
    assert init.init_case == "dry-base"
    assert init.init_noise_level == 0.5
    assert any(take.prompt.kind == "music" for take in fp16)


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("duration_s", True, "dry-base.duration_s"),
        ("cfg", float("nan"), "dry-base.cfg"),
        ("steps", 0, "dry-base.steps"),
        ("seeds", [47, 47], "duplicates fp16 seed"),
        ("precisions", ["int8"], "dry-base.precisions"),
        ("sampler", "unknown", "dry-base.sampler"),
        ("prompt", "missing", "dry-base.prompt"),
        ("init_case", "dry-init", "must precede"),
        ("init_noise_level", 0.5, "requires an init_case"),
        ("unexpected", 1, "supported fields"),
    ],
)
def test_invalid_matrix(tmp_path: Path, field: str, value: object, error: str) -> None:
    config = json.loads(CONFIG.read_text())
    config["cases"]["dry-base"][field] = value
    path = tmp_path / "matrix.json"
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError, match=error):
        load_matrix(path)


def test_result_writes_keep_json_and_csv_separate(tmp_path: Path) -> None:
    csv_path = tmp_path / "results.csv"
    results: dict[str, object] = {"status": "loading", "takes": []}
    write_results(tmp_path, results)
    assert json.loads((tmp_path / "results.json").read_text()) == results
    assert csv_path.read_bytes() == b""

    results = {
        "status": "complete",
        "takes": [{"id": "cold", "clap_prompt_cosine": 0.5}],
    }
    write_results(tmp_path, results)
    assert json.loads((tmp_path / "results.json").read_text()) == results
    assert csv_path.read_bytes() == b"id,clap_prompt_cosine\ncold,0.5\n"
