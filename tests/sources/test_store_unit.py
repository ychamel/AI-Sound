"""Focused store tests for WAV parsing and immutable source handling."""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

import numpy as np
import pytest
from conftest import metadata
from wavs import write_pcm_wav

from tide.common import TideError
from tide.store import ingest, lineage, read_native, record
from tide.store.native_wav import wav_format


_PCM_GUID = bytes.fromhex("0100000000001000800000aa00389b71")


def _chunk(chunk_id: bytes, body: bytes) -> bytes:
    padding = b"\x00" if len(body) & 1 else b""
    return chunk_id + struct.pack("<I", len(body)) + body + padding


def _write_extensible_pcm(path: Path) -> Path:
    channels = 2
    rate = 44100
    bit_depth = 24
    block_align = channels * (bit_depth // 8)
    fmt = struct.pack(
        "<HHIIHHH",
        0xFFFE,
        channels,
        rate,
        rate * block_align,
        block_align,
        bit_depth,
        22,
    )
    fmt += struct.pack("<HI", bit_depth, 3) + _PCM_GUID
    data = b"\x00\x00\x00\xff\xff\x7f"
    body = (
        b"WAVE"
        + _chunk(b"JUNK", b"abc")
        + _chunk(b"fmt ", fmt)
        + _chunk(b"data", data)
    )
    path.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)
    return path


def _write_pcm8(path: Path) -> Path:
    rate = 22050
    channels = 1
    bit_depth = 8
    block_align = channels
    samples = bytes((0, 128, 255))
    fmt = struct.pack(
        "<HHIIHH", 1, channels, rate, rate * block_align, block_align, bit_depth
    )
    body = b"WAVE" + _chunk(b"fmt ", fmt) + _chunk(b"data", samples)
    path.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)
    return path


def _set_parents(project: Path, source_id: str, parents: list[str]) -> Path:
    sidecar = project / "sources" / f"{source_id}.json"
    document = json.loads(sidecar.read_text(encoding="utf-8"))
    document["parents"] = parents
    sidecar.write_text(json.dumps(document), encoding="utf-8")
    return sidecar


def test_wav_format_reads_extensible_pcm_and_skips_odd_chunk(wav_dir):
    path = _write_extensible_pcm(wav_dir / "extensible.wav")

    assert wav_format(path) == {
        "rate": 44100,
        "channels": 2,
        "bit_depth": 24,
        "format": "pcm",
        "frames": 1,
    }


@pytest.mark.parametrize("bit_depth", [8, 32])
def test_ingest_accepts_integer_pcm_depths(project, wav_dir, bit_depth):
    if bit_depth == 8:
        path = _write_pcm8(wav_dir / "pcm8.wav")
    else:
        audio = np.array([[-0.75], [0.0], [0.75]], dtype=np.float64)
        path = write_pcm_wav(wav_dir / "pcm32.wav", 32000, audio, bits=32)

    source = ingest(project, path, metadata())
    native_rate, decoded = read_native(project, source["source_id"])

    assert source["bit_depth"] == bit_depth
    assert source["sample_rate"] == native_rate
    assert decoded.shape == (3, 1)
    assert np.isfinite(decoded).all()
    stored_master = project / "sources" / f"{source['source_id']}.wav"
    assert stored_master.read_bytes() == path.read_bytes()


def test_extant_master_without_sidecar_recovers_interrupted_ingest(project, make_wav):
    original = make_wav("interrupted.wav")
    source_id = hashlib.sha256(original.read_bytes()).hexdigest()
    sources = project / "sources"
    sources.mkdir()
    master = sources / f"{source_id}.wav"
    master.write_bytes(original.read_bytes())

    recovered = ingest(project, original, metadata(tags=["recovered"]))

    assert recovered["source_id"] == source_id
    assert master.read_bytes() == original.read_bytes()
    assert record(project, source_id)["tags"] == ["recovered"]
    assert (sources / f"{source_id}.json").is_file()


@pytest.mark.parametrize(
    ("mutate", "expected_path"),
    [
        (
            lambda doc: doc["provenance"]["rights"].pop("evidence"),
            "metadata/provenance/rights/evidence",
        ),
        (lambda doc: doc["parents"].append("A" * 64), "metadata/parents/0"),
    ],
)
def test_bad_metadata_reports_json_pointer(project, make_wav, mutate, expected_path):
    invalid = metadata()
    mutate(invalid)

    with pytest.raises(TideError) as error:
        ingest(project, make_wav("invalid.wav"), invalid)

    assert error.value.code == "INVALID_INPUT"
    assert error.value.path == expected_path


def test_duplicate_ingest_keeps_existing_sidecar_bytes(project, make_wav):
    path = make_wav("duplicate.wav")
    first = ingest(project, path, metadata(tags=["first"]))
    sidecar = project / "sources" / f"{first['source_id']}.json"
    original_sidecar = sidecar.read_bytes()

    duplicate = ingest(project, path, metadata(tags=["second"]))

    assert duplicate == first
    assert sidecar.read_bytes() == original_sidecar


def test_record_and_read_native_do_not_create_tide_directory(project, make_wav):
    source = ingest(project, make_wav("without-index.wav"), metadata())
    tide_directory = project / ".tide"
    assert not tide_directory.exists()

    assert record(project, source["source_id"])["source_id"] == source["source_id"]
    read_native(project, source["source_id"])

    assert not tide_directory.exists()


def test_lineage_rejects_cycle(project, make_wav):
    first = ingest(project, make_wav("first.wav", rate=44100), metadata())
    second = ingest(project, make_wav("second.wav", rate=32000), metadata())
    _set_parents(project, first["source_id"], [second["source_id"]])
    _set_parents(project, second["source_id"], [first["source_id"]])

    with pytest.raises(TideError) as error:
        lineage(project, [first["source_id"]])

    assert error.value.code == "INVALID_DOCUMENT"


def test_lineage_missing_ancestor_names_child_sidecar(project, make_wav):
    child = ingest(project, make_wav("child.wav"), metadata())
    child_sidecar = _set_parents(project, child["source_id"], ["a" * 64])

    with pytest.raises(TideError) as error:
        lineage(project, [child["source_id"]])

    assert error.value.code == "MISSING_SOURCE"
    assert error.value.path == str(child_sidecar)
