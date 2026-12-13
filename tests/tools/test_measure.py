"""Behavior tests for decoded audio measurements."""

from __future__ import annotations

import struct
import wave

import numpy as np
import pytest

from tide.review.measure import (
    alignment,
    check_onset,
    dc_offset,
    format_check,
    layer_sum_error,
    loop_seam,
    lufs_integrated,
    measure_file,
    onset,
    passages,
    peak,
    rms_dbfs,
)
from tide.review.wavio import WavHeader


def _sine(frames: int, amplitude: float = 0.1, frequency: float = 997) -> np.ndarray:
    t = np.arange(frames) / 48_000
    wave = np.rint(
        np.clip(amplitude * 32768 * np.sin(2 * np.pi * frequency * t), -32768, 32767)
    )
    return np.repeat(wave.astype(np.int16)[:, None], 2, axis=1)


def _mono_sine(frames: int, amplitude: float) -> np.ndarray:
    samples = _sine(frames, amplitude)
    samples[:, 1] = 0
    return samples


def test_format_check_accepts_stereo_pcm16_48k_and_reports_wrong_header() -> None:
    good = WavHeader(48_000, 2, 16, 1, 960)
    bad = WavHeader(44_100, 1, 24, 1, 959)

    assert format_check(good, expected_frames=960)["issues"] == []
    codes = {
        issue["code"] for issue in format_check(bad, expected_frames=960)["issues"]
    }
    assert {
        "FORMAT_SAMPLE_RATE",
        "FORMAT_CHANNELS",
        "FORMAT_BITS",
        "FORMAT_FRAME_COUNT",
    } <= codes


def test_peak_warns_fails_and_detects_consecutive_full_scale_samples() -> None:
    warning = peak(_sine(480, amplitude=0.95))
    failure = peak(_sine(480, amplitude=0.995))
    square = np.tile(np.array([32767, -32768], dtype=np.int16)[:, None], (2, 2))
    clipped = peak(square)

    assert any(issue["code"] == "PEAK_HEADROOM" for issue in warning["issues"])
    assert any(issue["code"] == "PEAK_LIMIT" for issue in failure["issues"])
    assert any(issue["code"] == "CLIPPING" for issue in clipped["issues"])
    assert peak(_sine(480, amplitude=0.5))["issues"] == []


def test_dc_offset_reports_channel_mean_and_threshold() -> None:
    clean = np.random.default_rng(4).integers(
        -1000, 1000, size=(4096, 2), dtype=np.int16
    )
    shifted = clean.copy()
    shifted[:, 0] += 2000

    assert dc_offset(clean)["issues"] == []
    assert dc_offset(np.array([[-0.002, 0.002]]))["issues"] == []
    warning = dc_offset(np.array([[-0.0105, 0.02]]))
    assert warning["offsets"] == [-0.0105, 0.02]
    assert isinstance(warning["issues"], list)
    assert [(i["code"], i["threshold"]) for i in warning["issues"]] == [
        ("DC_OFFSET_WARNING", 0.002),
        ("DC_OFFSET_WARNING", 0.002),
    ]
    report = dc_offset(shifted)
    assert isinstance(report["offsets"], list)
    assert report["offsets"][0] == pytest.approx(2000 / 32768, abs=0.002)
    assert isinstance(report["issues"], list)
    assert [(i["code"], i["threshold"]) for i in report["issues"]] == [
        ("DC_OFFSET", 0.02)
    ]


def test_passages_merge_loud_windows_and_rms_is_labeled() -> None:
    signal = np.zeros((38_400, 2), dtype=np.int16)
    signal[:19_200] = _sine(19_200, amplitude=0.1)
    signal[19_200:38_400] = _sine(19_200, amplitude=0.1)

    result = passages(signal)
    assert result["passages"] == [[0, 38_400]]
    measured = rms_dbfs(signal, result["passages"])
    assert measured["method"] == "rms"
    assert measured["passages"][0]["rms_dbfs"] == pytest.approx(-23.01, abs=0.1)


def test_silence_has_no_passages_or_integrated_loudness() -> None:
    silence = np.zeros((48_000, 2), dtype=np.int16)

    assert passages(silence)["passages"] == []
    assert lufs_integrated(silence)["lufs_integrated"] is None


def test_integrated_loudness_matches_stereo_and_single_channel_calibration() -> None:
    stereo = lufs_integrated(_sine(480_000, amplitude=10 ** (-20 / 20)))
    single = lufs_integrated(_mono_sine(480_000, amplitude=1.0))

    assert stereo["lufs_integrated"] == pytest.approx(-20.0, abs=0.1)
    assert single["lufs_integrated"] == pytest.approx(-3.01, abs=0.1)
    assert "BS.1770-4" in stereo["method"]


def test_onset_finds_first_crossing_and_checks_frame_tolerance() -> None:
    signal = np.zeros((1000, 2), dtype=np.int16)
    signal[321, 1] = 1000

    found = onset(signal, threshold_dbfs=-40)
    assert found["frame"] == 321
    assert check_onset(found, expected=322)["issues"] == []
    assert check_onset(found, expected=400)["issues"]


def test_loop_seam_accepts_periodic_sine_and_rejects_a_click() -> None:
    signal = _sine(19_200, amplitude=0.2, frequency=1000)
    loop = (0, len(signal))
    clean = loop_seam(signal, loop)
    clicked = signal.copy()
    clicked[-1] = 25_000

    assert clean["ratio"] <= 6
    assert loop_seam(clicked, loop)["issues"]


def test_layer_sum_error_uses_clipped_int16_sum_and_lsb_threshold() -> None:
    mix = np.zeros((64, 2), dtype=np.int16)
    quiet = np.zeros_like(mix)
    small_error = quiet.copy()
    small_error[0, 0] = 3
    large_error = quiet.copy()
    large_error[0, 1] = 10

    assert layer_sum_error(small_error, [quiet])["issues"] == []
    result = layer_sum_error(large_error, [quiet])
    assert result["max_error_lsb"] == 10
    assert result["issues"][0]["unit"] == "LSB"
    clipped = layer_sum_error(
        mix, [np.full_like(mix, 30_000), np.full_like(mix, 30_000)]
    )
    assert clipped["max_error_lsb"] == 32767


def test_alignment_checks_frames_and_sample_rate() -> None:
    files = {
        "a.wav": WavHeader(48_000, 2, 16, 1, 100),
        "b.wav": WavHeader(44_100, 2, 16, 1, 99),
    }

    codes = {issue["code"] for issue in alignment(files, expected=100)["issues"]}
    assert {"ALIGNMENT_SAMPLE_RATE", "ALIGNMENT_FRAME_COUNT"} <= codes


def test_measure_file_reports_wrong_wave_header(tmp_path) -> None:
    path = tmp_path / "wrong.wav"
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(3)
        output.setframerate(44_100)
        output.writeframes(struct.pack("<3s", b"\x00\x00\x00") * 100)

    report = measure_file(path, expected_frames=100)
    codes = {issue["code"] for issue in report["issues"]}
    assert {"FORMAT_SAMPLE_RATE", "FORMAT_CHANNELS", "FORMAT_BITS"} <= codes


def test_measurements_do_not_depend_on_how_audio_was_generated_in_chunks() -> None:
    whole = _sine(48_000, 0.2)
    pieces = [whole[:17_000], whole[17_000:31_000], whole[31_000:]]
    chunked = np.concatenate([piece.copy() for piece in pieces], axis=0)

    assert peak(whole) == peak(chunked)
    assert passages(whole) == passages(chunked)
    assert lufs_integrated(whole) == lufs_integrated(chunked)
