"""Acceptance behaviour of tide.store against real WAV files (contract: python.v1 and rights.v1)."""

from __future__ import annotations

import json

import numpy as np
import pytest
from conftest import metadata
from wavs import noise, tone

from tide.common import TideError, sha256_file
from tide.store import ingest, ingest_audio, lineage, read_native, record, search


def test_high_rate_master_is_preserved_byte_for_byte(project, make_wav):
    src = make_wav(
        "hi.wav", rate=96000, audio=tone(96000, 0.5, 1000, channels=2), bits=24
    )
    rec = ingest(project, src, metadata(tags=["bell"], pitch_hz=1000.0))
    sid = rec["source_id"]
    assert sid == sha256_file(src)
    assert (project / "sources" / f"{sid}.wav").read_bytes() == src.read_bytes()
    assert (rec["sample_rate"], rec["channels"], rec["frames"], rec["bit_depth"]) == (
        96000,
        2,
        48000,
        24,
    )
    assert rec["duration_s"] == pytest.approx(0.5)
    assert (
        json.loads((project / "sources" / f"{sid}.json").read_text())["source_id"]
        == sid
    )
    rate, audio = read_native(project, sid)
    assert rate == 96000 and audio.shape == (48000, 2)
    np.testing.assert_allclose(audio[:, 0], tone(96000, 0.5, 1000)[:, 0], atol=2e-6)


def test_sidecars_without_bit_depth_are_accepted(project, make_wav):
    rec = ingest(project, make_wav("a.wav"), metadata())
    sidecar = project / "sources" / f"{rec['source_id']}.json"
    legacy = json.loads(sidecar.read_text())
    del legacy["bit_depth"]
    sidecar.write_text(json.dumps(legacy))
    assert "bit_depth" not in record(project, rec["source_id"])
    assert search(project)[0]["source_id"] == rec["source_id"]


def test_float_mono_44k_keeps_native_format(project, make_wav):
    src = make_wav("f.wav", rate=44100, audio=noise(44100, 0.2), floating=True)
    rec = ingest(project, src, metadata())
    assert (rec["sample_rate"], rec["channels"], rec["bit_depth"]) == (44100, 1, 32)
    assert read_native(project, rec["source_id"])[1].shape == (8820, 1)


def test_duplicate_ingest_is_idempotent_and_permission_conflict_is_refused(
    project, make_wav
):
    src = make_wav("a.wav")
    first = ingest(project, src, metadata(tags=["a"]))
    sidecar = project / "sources" / f"{first['source_id']}.json"
    before = sidecar.read_bytes()
    assert (
        ingest(project, src, metadata(tags=["other"]))["source_id"]
        == first["source_id"]
    )
    assert sidecar.read_bytes() == before
    with pytest.raises(TideError) as err:
        ingest(project, src, metadata(game="deny"))
    assert err.value.code == "INVALID_INPUT" and "game" in err.value.path
    assert sidecar.read_bytes() == before


def test_record_detects_tampering_and_missing_files(project, make_wav):
    rec = ingest(project, make_wav("a.wav"), metadata())
    sid = rec["source_id"]
    wav = project / "sources" / f"{sid}.wav"
    original = wav.read_bytes()
    wav.write_bytes(original[:-4] + b"\x01\x02\x03\x04")
    with pytest.raises(TideError) as err:
        record(project, sid)
    assert err.value.code == "CHECK_FAILED" and sid in err.value.path
    wav.unlink()
    with pytest.raises(TideError) as err:
        read_native(project, sid)
    assert err.value.code == "MISSING_SOURCE"
    with pytest.raises(TideError) as err:
        record(project, "f" * 64)
    assert err.value.code == "MISSING_SOURCE"
    with pytest.raises(TideError) as err:
        record(project, "not-a-hash")
    assert err.value.code == "INVALID_INPUT"


def test_checked_in_sidecars_work_without_database_or_worker(project, make_wav):
    sid = ingest(project, make_wav("a.wav"), metadata())["source_id"]
    index = project / ".tide" / "index.sqlite3"
    index.unlink(missing_ok=True)
    assert record(project, sid)["source_id"] == sid
    read_native(project, sid)
    assert not index.exists(), "record/read_native must not create the database"


def test_metadata_is_validated_with_json_pointers(project, make_wav):
    src = make_wav("a.wav")
    bad = metadata()
    del bad["provenance"]["rights"]["evidence"]
    with pytest.raises(TideError) as err:
        ingest(project, src, bad)
    assert err.value.code == "INVALID_INPUT" and "evidence" in err.value.path
    model = metadata()
    model["provenance"]["kind"] = "model"
    with pytest.raises(TideError) as err:
        ingest(project, src, model)
    assert err.value.code == "INVALID_INPUT" and any(
        k in err.value.path + err.value.message
        for k in ("seed", "prompt", "model", "revision")
    )
    unknown = metadata(game="unknown", pack="unknown")
    unknown["provenance"]["rights"]["evidence"] = []
    assert (
        ingest(project, src, unknown)["provenance"]["rights"]["game"] == "unknown"
    )  # evidence only needed to allow
    assert not (project / "sources" / "x.wav").exists()


def test_parents_resolve_and_lineage_returns_ancestors(project, make_wav):
    root = ingest(
        project, make_wav("root.wav", audio=tone(48000, 0.2, 300)), metadata()
    )
    mid = ingest(
        project,
        make_wav("mid.wav", audio=tone(48000, 0.2, 310)),
        metadata(parents=[root["source_id"]]),
    )
    leaf = ingest(
        project,
        make_wav("leaf.wav", audio=tone(48000, 0.2, 320)),
        metadata(parents=[mid["source_id"]]),
    )
    closure = lineage(project, [leaf["source_id"]])
    assert list(closure) == sorted(
        [root["source_id"], mid["source_id"], leaf["source_id"]]
    )
    with pytest.raises(TideError) as err:
        ingest(
            project,
            make_wav("orphan.wav", audio=tone(48000, 0.2, 330)),
            metadata(parents=["a" * 64]),
        )
    assert err.value.code == "MISSING_SOURCE"
    (project / "sources" / f"{root['source_id']}.json").unlink()
    with pytest.raises(TideError) as err:
        lineage(project, [leaf["source_id"]])
    assert err.value.code == "MISSING_SOURCE"


def test_ingest_audio_stores_native_rate_without_resampling(project):
    audio = (
        0.4 * np.sin(np.linspace(0, 200, 44100))[:, None] * np.ones((1, 2))
    ).astype(np.float32)
    rec = ingest_audio(project, 44100, audio, metadata(tags=["generated"]))
    rate, back = read_native(project, rec["source_id"])
    assert rate == 44100 and back.shape == audio.shape
    np.testing.assert_allclose(back, audio, atol=1.5e-7)
    with pytest.raises(TideError) as err:
        ingest_audio(project, 44100, audio * 4, metadata())
    assert err.value.code == "INVALID_INPUT"


@pytest.fixture
def corpus(project, make_wav):
    """Five sounds with distinct tags and spectra, standing in for a small library."""
    from scipy.signal import butter, lfilter

    rate = 48000
    low = (
        lfilter(*butter(2, 120, fs=rate), noise(rate, 1.0, seed=3, amp=1.0), axis=0) * 3
    )
    env = np.exp(-6 * np.linspace(0, 1, rate))[:, None]
    items = {
        "chime_a": (
            tone(rate, 1.0, 1800) * env,
            ["chime", "metal", "gate"],
            1800.0,
            "bright metal chime unlock",
        ),
        "chime_b": (
            tone(rate, 1.0, 2100) * env,
            ["chime", "metal"],
            2100.0,
            "glassy upper chime",
        ),
        "rumble": (low, ["rumble", "low", "ambience"], None, "distant sea rumble"),
        "hiss": (
            noise(rate, 1.0, seed=9, amp=0.2),
            ["wash", "noise", "ambience"],
            None,
            "foam hiss",
        ),
        "thump": (
            tone(rate, 0.3, 70)
            * np.exp(-20 * np.linspace(0, 1, int(rate * 0.3)))[:, None],
            ["impact", "low"],
            70.0,
            "wood thump",
        ),
    }
    ids = {}
    for name, (audio, tags, pitch, prompt) in items.items():
        rec = ingest(
            project,
            make_wav(f"{name}.wav", rate=rate, audio=audio),
            metadata(tags=tags, pitch_hz=pitch, prompt=prompt, origin=name),
        )
        ids[name] = rec["source_id"]
    return ids


def test_search_text_tags_and_rights_fields(project, corpus):
    hits = search(project, query="chime")
    assert {h["source_id"] for h in hits[:2]} == {corpus["chime_a"], corpus["chime_b"]}
    top = hits[0]
    assert set(top) >= {
        "source_id",
        "tags",
        "duration_s",
        "pitch_hz",
        "game",
        "pack",
        "record",
        "score",
    }
    assert top["game"] == "allow" and top["record"].endswith(f"{top['source_id']}.json")
    assert [h["source_id"] for h in search(project, tags=["ambience", "low"])] == [
        corpus["rumble"]
    ]
    assert search(project, query="chime", limit=1)[0]["source_id"] in {
        corpus["chime_a"],
        corpus["chime_b"],
    }
    assert len(search(project, limit=3)) == 3
    assert search(project, query="zebra") == []
    with pytest.raises(TideError) as err:
        search(project, limit=0)
    assert err.value.code == "INVALID_INPUT"


def test_index_is_rebuildable_and_changes_follow_sidecars(project, corpus, make_wav):
    before = [h["source_id"] for h in search(project, query="low")]
    pin = project / ".tide" / "pins" / "approved" / "manifest.json"
    pin.parent.mkdir(parents=True)
    pin.write_text("{}")
    index = project / ".tide" / "index.sqlite3"
    assert index.exists()
    index.unlink()
    assert [h["source_id"] for h in search(project, query="low")] == before
    new = ingest(
        project,
        make_wav("new.wav", audio=tone(48000, 0.2, 500)),
        metadata(tags=["fresh"]),
    )
    assert [h["source_id"] for h in search(project, tags=["fresh"])] == [
        new["source_id"]
    ]
    assert pin.read_text() == "{}", "the index is disposable, pins beside it are not"
    (project / "sources" / f"{new['source_id']}.json").unlink()
    (project / "sources" / f"{new['source_id']}.wav").unlink()
    assert search(project, tags=["fresh"]) == []


def test_similarity_orders_by_spectral_character(project, corpus):
    ranked = [h["source_id"] for h in search(project, like=corpus["chime_a"], limit=5)]
    assert ranked[0] == corpus["chime_a"] or ranked[1] == corpus["chime_a"]
    assert corpus["chime_b"] in ranked[:2]
    assert ranked.index(corpus["chime_b"]) < ranked.index(corpus["hiss"])
