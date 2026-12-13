"""Behavior of tide.common: WAV round trips, rounding, hashing and errors."""

import struct

import numpy as np
import pytest

from tide.common import TideError, digest, pcm16_bytes, read_wav, sha256_file, write_wav


def test_pcm16_rounds_half_even_and_clips():
    audio = np.array([[0.5 / 32768, 1.5 / 32768], [2.0, -2.0]])
    assert np.frombuffer(pcm16_bytes(audio), "<i2").tolist() == [0, 2, 32767, -32768]


def test_write_read_roundtrip_is_exact_for_pcm_grid(tmp_path):
    ints = np.array([[0, 1], [-32768, 32767], [100, -100]], dtype=np.int16)
    path = tmp_path / "a.wav"
    write_wav(path, ints / 32768.0)
    rate, back = read_wav(path)
    assert rate == 48000 and back.shape == (3, 2)
    assert np.array_equal(np.rint(back * 32768).astype(np.int16), ints)
    assert path.stat().st_size == 44 + 12


def test_write_wav_is_deterministic(tmp_path):
    audio = np.linspace(-0.5, 0.5, 200).reshape(100, 2)
    write_wav(tmp_path / "a.wav", audio)
    write_wav(tmp_path / "b.wav", audio)
    assert sha256_file(tmp_path / "a.wav") == sha256_file(tmp_path / "b.wav")


@pytest.mark.parametrize("bad", [np.zeros((4, 1)), np.zeros(4), np.full((4, 2), np.nan)])
def test_write_wav_rejects_bad_audio(tmp_path, bad):
    with pytest.raises(TideError) as err:
        write_wav(tmp_path / "x.wav", bad)
    assert err.value.code == "INVALID_INPUT" and err.value.hint


def _wav(rate: int, channels: int, bits: int, tag: int, body: bytes) -> bytes:
    fmt = struct.pack("<HHIIHH", tag, channels, rate, rate * channels * bits // 8, channels * bits // 8, bits)
    return (b"RIFF" + struct.pack("<I", 28 + len(body)) + b"WAVEfmt " + struct.pack("<I", 16) + fmt +
            b"data" + struct.pack("<I", len(body)) + body)


def test_read_high_rate_mono_24bit(tmp_path):
    samples = [0, 1 << 22, -(1 << 22)]
    body = b"".join((s & 0xFFFFFF).to_bytes(3, "little") for s in samples)
    path = tmp_path / "hi.wav"
    path.write_bytes(_wav(96000, 1, 24, 1, body))
    rate, audio = read_wav(path)
    assert rate == 96000 and audio.shape == (3, 1)
    assert audio[:, 0].tolist() == [0.0, 0.5, -0.5]


def test_read_float32(tmp_path):
    path = tmp_path / "f.wav"
    path.write_bytes(_wav(44100, 2, 32, 3, np.array([0.25, -0.25], "<f4").tobytes()))
    assert read_wav(path)[1].tolist() == [[0.25, -0.25]]


def test_read_rejects_garbage_and_missing(tmp_path):
    (tmp_path / "g.wav").write_bytes(b"nope")
    with pytest.raises(TideError) as err:
        read_wav(tmp_path / "g.wav")
    assert err.value.code == "INVALID_INPUT"
    with pytest.raises(TideError) as err:
        read_wav(tmp_path / "missing.wav")
    assert err.value.code == "IO_ERROR"


def test_digest_is_key_order_independent_and_error_dict():
    assert digest({"a": 1, "b": [1, 2]}) == digest({"b": [1, 2], "a": 1})
    assert digest({"a": 1}) != digest({"a": 2})
    assert TideError("X", "p", "m").as_dict() == {"code": "X", "path": "p", "message": "m"}
    assert TideError("X", "p", "m", "h").as_dict()["hint"] == "h"
