"""Behavior tests for waveform, spectrogram and phase review artifacts."""

from __future__ import annotations

import hashlib
import json
import struct
import zlib
from pathlib import Path

import numpy as np

from tide.review.diagnostics import write_diagnostics
from tide.review.png import read_png_size


def _write_wav(path: Path, samples: np.ndarray) -> None:
    import wave

    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(48_000)
        wav.writeframes(np.asarray(samples, dtype="<i2").tobytes())


def _write_review(
    directory: Path, layers: dict[str, np.ndarray], mix: np.ndarray
) -> Path:
    review_dir = directory / "review"
    files_dir = review_dir / "audio"
    profile = {"mix": "audio/mix.wav", "layers": {}}
    _write_wav(files_dir / "mix.wav", mix)
    for name, samples in layers.items():
        relative_path = f"audio/{name}.wav"
        profile["layers"][name] = relative_path
        _write_wav(review_dir / relative_path, samples)
    document = {
        "version": 1,
        "target": "test-scene",
        "sample_rate": 48_000,
        "frames": len(mix),
        "markers": [],
        "profiles": {"A": profile},
        "metrics": "comparison.json",
        "generated_for_revision": "rev-123",
    }
    review_path = review_dir / "review.json"
    review_path.write_text(json.dumps(document), encoding="utf-8")
    return review_path


def _png_bytes(path: Path) -> tuple[tuple[int, int], bytes]:
    data = path.read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    position = 8
    width = height = 0
    compressed = bytearray()
    while position < len(data):
        size = struct.unpack_from(">I", data, position)[0]
        kind = data[position + 4 : position + 8]
        payload = data[position + 8 : position + 8 + size]
        crc = struct.unpack_from(">I", data, position + 8 + size)[0]
        assert zlib.crc32(kind + payload) & 0xFFFFFFFF == crc
        if kind == b"IHDR":
            width, height, depth, color_type, compression, filtering, interlace = (
                struct.unpack(">IIBBBBB", payload)
            )
            assert (depth, color_type, compression, filtering, interlace) == (
                8,
                2,
                0,
                0,
                0,
            )
        elif kind == b"IDAT":
            compressed.extend(payload)
        position += size + 12
    decoded = zlib.decompress(compressed)
    stride = width * 3
    assert len(decoded) == (stride + 1) * height
    assert all(decoded[row * (stride + 1)] == 0 for row in range(height))
    return (width, height), decoded


def _signals(frames: int = 9_600) -> tuple[dict[str, np.ndarray], np.ndarray]:
    time = np.arange(frames, dtype=np.float64) / 48_000
    tone = np.rint(0.5 * np.sin(2 * np.pi * 1_000 * time) * 32767).astype(np.int16)
    rng = np.random.default_rng(12)
    noise = rng.integers(-12_000, 12_001, size=(frames, 2), dtype=np.int16)
    layers = {
        "score": np.column_stack((tone, tone)),
        "pulse": noise,
        "ambience": np.column_stack((tone, -tone)),
    }
    return layers, np.zeros((frames, 2), dtype=np.int16)


def test_review_diagnostics_cover_three_layers_and_are_deterministic(
    tmp_path: Path,
) -> None:
    layers, mix = _signals()
    review = _write_review(tmp_path, layers, mix)

    result_path = write_diagnostics(review, columns=8)
    result = json.loads(result_path.read_text(encoding="utf-8"))

    assert result_path == review.parent / "diagnostics" / "diagnostics.json"
    assert result["version"] == 1
    assert result["review"] == "../review.json"
    assert result["target"] == "test-scene"
    assert result["generated_for_revision"] == "rev-123"
    assert result["summary"]["file_count"] == 4
    assert set(result["entries"]) == {"A.mix", "A.score", "A.pulse", "A.ambience"}

    score = result["entries"]["A.score"]
    assert score["file"] == "audio/score.wav"
    assert (
        score["sha256"]
        == hashlib.sha256((review.parent / score["file"]).read_bytes()).hexdigest()
    )
    assert score["frames"] == 9_600
    assert score["sample_rate"] == 48_000
    assert len(score["waveform"]["columns"]) == 8
    assert score["spectrogram"]["n_fft"] == 2_048
    assert score["spectrogram"]["hop"] == 1_024
    assert score["spectrogram"]["window"] == "hann"
    assert abs(score["spectrogram"]["dominant_hz"] - 1_000) <= 48_000 / 2_048
    assert abs(score["spectrogram"]["centroid_hz"] - 1_000) < 30
    assert all(
        value is not None and abs(value - 1.0) < 1e-6
        for value in score["phase"]["correlation"]
    )
    assert all(
        value is not None and abs(value + 1.0) < 1e-6
        for value in result["entries"]["A.ambience"]["phase"]["correlation"]
    )
    assert all(
        value is not None and abs(value) < 0.05
        for value in result["entries"]["A.pulse"]["phase"]["correlation"]
    )
    assert all(
        value is None for value in result["entries"]["A.mix"]["phase"]["correlation"]
    )
    assert score["units"]["waveform"] == "full_scale_amplitude_fraction"
    assert score["units"]["spectrogram"] == "dBFS"
    assert score["units"]["correlation"] == "dimensionless"

    image_paths = [
        result_path.parent / entry[field]["image"]
        for entry in result["entries"].values()
        for field in ("spectrogram", "phase")
    ]
    image_paths.extend(
        result_path.parent / entry["waveform"]["image"]
        for entry in result["entries"].values()
    )
    assert len(image_paths) == 12
    for path in image_paths:
        size, _ = _png_bytes(path)
        assert read_png_size(path) == size
        if path.name.endswith("_waveform.png"):
            assert size == (8, 128)
        elif path.name.endswith("_spectrogram.png"):
            assert size[0] <= 8
            assert size[1] == 256
        else:
            assert size == (2, 129)

    previous = {path.name: path.read_bytes() for path in image_paths}
    previous_json = result_path.read_bytes()
    second_result = write_diagnostics(review, columns=8)
    assert second_result.read_bytes() == previous_json
    assert {path.name: path.read_bytes() for path in image_paths} == previous
    assert len(previous_json) < 200_000


def test_waveform_columns_preserve_ramp_extrema(tmp_path: Path) -> None:
    ramp = np.arange(-8_000, 8_000, dtype=np.int16)
    samples = np.column_stack((ramp, ramp))
    review = _write_review(tmp_path, {"score": samples}, np.zeros_like(samples))

    output = write_diagnostics(review, columns=4)
    result = json.loads(output.read_text(encoding="utf-8"))
    observed = result["entries"]["A.score"]["waveform"]["columns"]
    expected = []
    for indices in np.array_split(np.arange(len(ramp)), 4):
        expected.append(
            [
                round(int(ramp[indices].min()) / 32768, 4),
                round(int(ramp[indices].max()) / 32768, 4),
            ]
        )
    assert observed == expected
