"""Unit coverage for source descriptors, index recovery and search ranking."""

from __future__ import annotations

import time

import numpy as np
import pytest
from conftest import metadata
from scipy.signal import resample_poly
from wavs import tone

from tide.common import TideError
from tide.store import ingest, search
from tide.store.descriptors import describe, distance
from tide.store.index import sync


def test_descriptors_are_finite_for_silence_and_stable_across_channels_and_rates():
    silence = np.zeros((2048, 2), dtype=np.float32)
    silent_vector = describe(48000, silence)
    assert len(silent_vector) == 12
    assert all(np.isfinite(value) for value in silent_vector)
    assert silent_vector[0] == -120.0
    assert silent_vector == describe(96000, silence)

    mono = tone(48000, 0.25, 1200.0)
    stereo = np.repeat(mono, 2, axis=1)
    np.testing.assert_allclose(
        describe(48000, stereo), describe(48000, mono), atol=1e-12
    )

    high_rate = resample_poly(mono, 2, 1, axis=0)
    assert distance(describe(48000, mono), describe(96000, high_rate)) < 0.1
    assert distance(silent_vector, silent_vector) == 0.0


def test_corrupt_index_rebuilds_without_touching_pins(project, make_wav):
    rec = ingest(project, make_wav("one.wav"), metadata(tags=["one"]))
    assert sync(project) == {"added": 1, "updated": 0, "removed": 0}

    pin = project / ".tide" / "pins" / "keep.json"
    pin.parent.mkdir(parents=True)
    pin.write_text("protected")
    index = project / ".tide" / "index.sqlite3"
    index.write_bytes(b"not a sqlite database")

    assert sync(project) == {"added": 1, "updated": 0, "removed": 0}
    assert search(project, tags=["one"])[0]["source_id"] == rec["source_id"]
    assert pin.read_text() == "protected"


def test_sync_removes_stale_sources(project, make_wav):
    rec = ingest(project, make_wav("stale.wav"), metadata(tags=["stale"]))
    sync(project)
    (project / "sources" / f"{rec['source_id']}.json").unlink()
    (project / "sources" / f"{rec['source_id']}.wav").unlink()

    assert sync(project) == {"added": 0, "updated": 0, "removed": 1}
    assert search(project, tags=["stale"]) == []


def test_like_ranking_keeps_source_and_applies_tag_filter(project, make_wav):
    first = ingest(
        project,
        make_wav("first.wav", audio=tone(48000, 0.1, 600.0)),
        metadata(tags=["warm"]),
    )
    second = ingest(
        project,
        make_wav("second.wav", audio=tone(48000, 0.1, 610.0)),
        metadata(tags=["cool"]),
    )

    all_hits = search(project, like=first["source_id"], limit=10)
    assert {hit["source_id"] for hit in all_hits} == {
        first["source_id"],
        second["source_id"],
    }
    assert all_hits[0]["source_id"] == first["source_id"]
    assert [
        hit["source_id"]
        for hit in search(project, like=first["source_id"], tags=["COOL"])
    ] == [second["source_id"]]

    with pytest.raises(TideError) as err:
        search(project, like="f" * 64)
    assert err.value.code == "MISSING_SOURCE"


def test_sync_handles_two_hundred_tiny_sources_quickly(project, make_wav):
    for index in range(200):
        audio = np.full((32, 1), (index + 1) / 1000.0, dtype=np.float32)
        ingest(
            project,
            make_wav(f"tiny-{index}.wav", rate=8000, audio=audio),
            metadata(tags=[f"tiny-{index}"]),
        )

    started = time.perf_counter()
    result = sync(project)
    elapsed = time.perf_counter() - started

    assert result == {"added": 200, "updated": 0, "removed": 0}
    assert elapsed < 3.0
