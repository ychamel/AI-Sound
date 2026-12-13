"""T5 acceptance: the checked-in Tide Gate score, native sources and their rendered stems."""

from __future__ import annotations

import json
from pathlib import Path

import music_fixtures as fx
import numpy as np
import pytest
from music_fixtures import BAR, INITIAL

from tide.common import read_wav, sha256_file
from tide.music import (
    compile_score,
    music_layers,
    render_stem,
    schedule,
    state_at,
    validate_score,
)
from tide.music.bake import bake_sources
from tide.music.notes import stem_notes
from tide.schemas.documents import schema_errors

PROJECT = Path(__file__).resolve().parents[2] / "examples" / "tide_gate"
SCORE_PATH = PROJECT / "scores" / "causeway.json"
SOURCES = PROJECT / "sources"


@pytest.fixture(scope="module")
def score() -> dict:
    return json.loads(SCORE_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def records() -> dict:
    return {
        p.stem: json.loads(p.read_text(encoding="utf-8"))
        for p in SOURCES.glob("*.json")
    }


@pytest.fixture(scope="module")
def read_source():
    def read(source_id: str):
        return read_wav(SOURCES / f"{source_id}.wav")

    return read


@pytest.fixture(scope="module")
def music(score) -> dict:
    return compile_score(score)


@pytest.fixture(scope="module")
def stems(score, read_source) -> dict:
    return {stem: render_stem(score, stem, read_source) for stem in score["stems"]}


def test_score_matches_the_schema_and_validates_against_its_sources(score, records):
    assert schema_errors(score, "scores/causeway.json") == []
    validate_score(score, records=records, buses=fx.BUSES, events=fx.EVENTS)


def test_score_has_the_reserved_shape(score, music):
    assert (
        score["id"] == "causeway"
        and score["meter"] == [4, 4]
        and score["tempo"] == [{"tick": 0, "bpm": 96}]
    )
    assert [s["id"] for s in score["sections"]] == ["shore", "beyond"]
    assert music["sections"][0] == {
        "id": "shore",
        "start_frame": 0,
        "end_frame": 8 * BAR,
        "loop": True,
    }
    assert (
        music["bars"][3] == 360_000
        and music["bars"][6] == 720_000
        and music["beats"][1] == 30_000
    )
    assert {k: v["min_level"] for k, v in score["stems"].items()} == {
        "score": 0,
        "pulse": 1,
        "crest": 2,
    }
    assert all(
        v["bus"] == "music" and v["gain_db"] <= 0 for v in score["stems"].values()
    )
    pairs = {(t["from"], t["to"]) for t in score["transitions"]}
    assert pairs == {("shore", "beyond"), ("beyond", "shore")}
    assert (
        next(t for t in score["transitions"] if t["to"] == "beyond")["stinger_event_id"]
        == "arrival"
    )
    assert score["level_quantize"] == "bar"


def test_motif_is_small_original_text_and_survives_reharmonization_and_a_new_timbre(
    score,
):
    theme = score["motifs"]["theme"]
    assert 4 <= len(theme["notes"]) <= 12
    notes = [
        n
        for n in stem_notes(score, "score")
        if n["part_index"]
        in {
            i
            for i, p in enumerate(score["stems"]["score"]["parts"])
            if p["motif"] == "theme"
        }
    ]
    shore = [n for n in notes if n["section"] == "shore"]
    beyond = [n for n in notes if n["section"] == "beyond"]
    assert shore and beyond
    rhythm = lambda ns: [n["tick"] - ns[0]["tick"] for n in ns[: len(theme["notes"])]]
    assert rhythm(shore) == rhythm(beyond)
    assert [n["midi"] for n in shore[: len(theme["notes"])]] != [
        n["midi"] for n in beyond[: len(theme["notes"])]
    ]
    assert {n["instrument"] for n in shore} != {n["instrument"] for n in beyond}


def test_native_sources_have_matching_hashes_rates_and_rights(records):
    assert len(records) >= 2
    for source_id, record in records.items():
        wav = SOURCES / f"{source_id}.wav"
        assert sha256_file(wav) == source_id == record["source_id"]
        rate, data = read_wav(wav)
        assert rate == record["sample_rate"] == 96_000 and data.shape == (
            record["frames"],
            record["channels"],
        )
        prov = record["provenance"]
        assert (
            prov["kind"] in {"synthesis", "score"} and prov["origin"] and prov["tools"]
        )
        rights = prov["rights"]
        assert (
            rights["game"] == "allow"
            and rights["pack"] == "allow"
            and rights["holder"]
            and rights["license"]
            and rights["evidence"]
        )


def test_checked_in_sources_are_reproducible_from_the_bake(tmp_path, records):
    baked = bake_sources(tmp_path)
    assert set(baked.values()) == set(records)
    for source_id in baked.values():
        assert (tmp_path / f"{source_id}.wav").read_bytes() == (
            SOURCES / f"{source_id}.wav"
        ).read_bytes()
        assert (
            json.loads((tmp_path / f"{source_id}.json").read_text())
            == records[source_id]
        )


def test_score_uses_the_native_sampler_and_the_baked_performance(score, records):
    sampler = [i for i in score["instruments"].values() if i["patch"] == "sampler"]
    assert sampler and all(i["source_id"] in records for i in sampler)
    performances = score["stems"]["crest"]["performances"]
    assert performances and all(p["source_id"] in records for p in performances)
    used = {
        part["instrument"] for stem in score["stems"].values() for part in stem["parts"]
    }
    assert any(score["instruments"][name]["patch"] == "sampler" for name in used)


def test_stems_are_aligned_full_length_and_have_headroom(stems, music):
    assert {k: v.shape for k, v in stems.items()} == {
        k: (12 * BAR, 2) for k in ("score", "pulse", "crest")
    }
    for name, audio in stems.items():
        assert audio.dtype == np.float32 and np.isfinite(audio).all()
        assert 0.05 < np.abs(audio).max() <= 0.5, name
        assert abs(float(audio.mean())) < 1e-3, name


def rms(audio: np.ndarray, lo: int, hi: int) -> float:
    return float(np.sqrt(np.mean(audio[lo:hi] ** 2)))


def test_score_and_pulse_have_content_in_every_replay_bar_and_the_pulse_strikes_on_each_downbeat(
    stems,
):
    for stem in ("score", "pulse"):
        for bar in range(8):
            assert rms(stems[stem], bar * BAR, (bar + 1) * BAR) > 1e-3, (stem, bar)
    for bar in range(1, 8):
        start = bar * BAR
        assert rms(stems["pulse"], start, start + 2400) > 3 * rms(
            stems["pulse"], start - 2400, start
        ), bar


def test_crest_is_silent_in_nothing_but_gated_by_level_so_the_replay_never_hears_it(
    stems, music
):
    assert rms(stems["crest"], 0, 12 * BAR) > 1e-3
    rows = schedule(
        music,
        INITIAL,
        [fx.level_action(330_240, 1), fx.level_action(700_800, 0)],
        8 * BAR,
    )
    layers = music_layers(music, stems, INITIAL, rows, 8 * BAR)
    assert not layers["crest"].any()
    assert (
        not layers["pulse"][:360_000].any()
        and layers["pulse"][362_400:720_000].any()
        and not layers["pulse"][722_400:].any()
    )
    assert np.array_equal(layers["score"], stems["score"][: 8 * BAR])


def test_three_levels_open_the_matching_stems(stems, music):
    rows = [fx.decision("level", 0, BAR, 2, "applied", BAR, 2400)]
    layers = music_layers(music, stems, INITIAL, rows, 4 * BAR)
    assert not layers["pulse"][:BAR].any() and not layers["crest"][:BAR].any()
    assert layers["pulse"][BAR + 2400 :].any() and layers["crest"][BAR + 2400 :].any()
    assert state_at(music, INITIAL, rows, 2 * BAR)["level"] == 2


def test_loop_seams_are_continuous_for_both_sections(stems, music):
    for section in music["sections"]:
        s, e = section["start_frame"], section["end_frame"]
        for name, audio in stems.items():
            typical = float(np.abs(np.diff(audio[e - 2000 : e], axis=0)).max())
            seam = float(np.abs(audio[e - 1] - audio[s]).max())
            assert seam <= 4 * typical + 1e-4, (section["id"], name, seam, typical)


def test_performance_onset_is_on_its_tick(score, stems, records):
    perf = score["stems"]["crest"]["performances"][0]
    start = round(perf["tick"] * 48_000 * 60 / (960 * 96))
    window = np.abs(stems["crest"][start : start + 24_000]).max(axis=1)
    assert window.max() > 0.01
    assert (
        int(np.argmax(window > 0.05 * window.max())) < 480
    )  # within 10 ms of the tick
