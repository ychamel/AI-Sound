"""Behavior tests for the review notes document and note normalization."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from tide.common import TideError
from tide.common.hashing import digest
from tide.review.notes import ensure_notes, load_notes, normalize_note, save_notes


def _stored_note(*, note_id: str = "note-1", frame: int = 12) -> dict[str, object]:
    return {
        "id": note_id,
        "frame": frame,
        "profile": "A",
        "text": "The transition sounds abrupt.",
        "author": "listener",
        "kind": "listener",
        "audio_sha256": "a" * 64,
    }


def _profile(mix: str, layer: str) -> dict[str, object]:
    return {"mix": mix, "layers": {"score": layer}}


def _expected_id(
    frame: int,
    profile: str,
    layer: str | None,
    text: str,
    author: str,
    kind: str,
    index: int,
) -> str:
    identity = "|".join(
        (str(frame), profile, layer or "", text, author, kind, str(index))
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:10]


def test_missing_and_materialized_empty_notes_have_distinct_revisions(
    tmp_path: Path,
) -> None:
    review = tmp_path / "review.json"
    review.write_text("{}", encoding="utf-8")
    notes_path = review.parent / "notes.json"

    assert load_notes(notes_path) == {"version": 1, "revision": "0", "notes": []}

    assert ensure_notes(review) == notes_path
    materialized = load_notes(notes_path)
    assert materialized == {
        "version": 1,
        "revision": digest([])[:12],
        "notes": [],
    }
    original_bytes = notes_path.read_bytes()
    assert json.loads(original_bytes) == {"version": 1, "notes": []}

    assert ensure_notes(review) == notes_path
    assert notes_path.read_bytes() == original_bytes


def test_save_and_load_notes_use_digest_of_the_notes_list(tmp_path: Path) -> None:
    notes_path = tmp_path / "notes.json"
    notes = [_stored_note()]

    saved = save_notes(notes_path, notes, base_revision="0")

    assert saved == {
        "version": 1,
        "revision": digest(notes)[:12],
        "notes": notes,
    }
    assert load_notes(notes_path) == saved
    assert json.loads(notes_path.read_text(encoding="utf-8")) == {
        "version": 1,
        "notes": notes,
    }


def test_stale_base_revision_conflicts_without_changing_current_notes(
    tmp_path: Path,
) -> None:
    notes_path = tmp_path / "notes.json"
    saved = save_notes(notes_path, [_stored_note()], base_revision="0")
    before = notes_path.read_bytes()

    with pytest.raises(TideError) as captured:
        save_notes(notes_path, [], base_revision="0")

    assert captured.value.code == "NOTES_CONFLICT"
    assert load_notes(notes_path) == saved
    assert notes_path.read_bytes() == before


def test_load_notes_rejects_a_malformed_document(tmp_path: Path) -> None:
    notes_path = tmp_path / "notes.json"
    notes_path.write_text('{"version": 2, "notes": []}', encoding="utf-8")

    with pytest.raises(TideError) as captured:
        load_notes(notes_path)

    assert captured.value.code == "INVALID_DOCUMENT"


def test_normalize_note_assigns_stable_id_and_hashes_profile_mix() -> None:
    profiles = {
        "A": _profile("audio/A.wav", "audio/A_score.wav"),
        "B": _profile("audio/B.wav", "audio/B_score.wav"),
    }
    hashes = {
        "audio/A.wav": "1" * 64,
        "audio/A_score.wav": "2" * 64,
        "audio/B.wav": "3" * 64,
        "audio/B_score.wav": "4" * 64,
    }
    looked_up: list[str] = []

    def audio_hash_of(path: str) -> str:
        looked_up.append(path)
        return hashes[path]

    note = {
        "frame": 4800,
        "profile": "B",
        "text": "A little bright here.",
        "author": "listener",
        "kind": "listener",
        "_position": 2,
    }

    normalized = normalize_note(
        note,
        frames=4800,
        profiles=profiles,
        layers=("score",),
        audio_hash_of=audio_hash_of,
    )

    assert normalized == {
        "id": _expected_id(
            4800, "B", None, "A little bright here.", "listener", "listener", 2
        ),
        "frame": 4800,
        "profile": "B",
        "text": "A little bright here.",
        "author": "listener",
        "kind": "listener",
        "audio_sha256": "3" * 64,
    }
    assert looked_up == ["audio/B.wav"]


def test_normalize_note_hashes_selected_layer_and_preserves_supplied_identity() -> None:
    profiles = {"A": _profile("audio/A.wav", "audio/A_score.wav")}
    looked_up: list[str] = []
    supplied_hash = "f" * 64
    note = {
        "id": "fixed-id",
        "frame": 3,
        "profile": "A",
        "layer": "score",
        "text": "Listen to the score stem.",
        "author": "reviewer",
        "kind": "critique",
        "audio_sha256": supplied_hash,
    }

    normalized = normalize_note(
        note,
        frames=10,
        profiles=profiles,
        layers=("score",),
        audio_hash_of=lambda _path: "6" * 64,
    )
    assert normalized == note
    assert looked_up == []

    del note["audio_sha256"]
    normalized = normalize_note(
        note,
        frames=10,
        profiles=profiles,
        layers=("score",),
        audio_hash_of=lambda path: "5" * 64 if path == "audio/A_score.wav" else "",
    )
    assert normalized["audio_sha256"] == "5" * 64


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"frame": True}, "frame"),
        ({"profile": "C"}, "profile"),
        ({"layer": "pulse"}, "layer"),
        ({"kind": "model"}, "kind"),
        ({"kind": "critique", "author": "listener"}, "author"),
    ],
)
def test_normalize_note_rejects_invalid_fields(
    change: dict[str, object], field: str
) -> None:
    note: dict[str, object] = {
        "frame": 2,
        "profile": "A",
        "text": "A note.",
        "author": "listener",
        "kind": "listener",
    }
    note.update(change)

    with pytest.raises(TideError) as captured:
        normalize_note(
            note,
            frames=10,
            profiles={"A": _profile("A.wav", "A_score.wav")},
            layers=("score",),
            audio_hash_of=lambda _path: "a" * 64,
        )

    assert captured.value.code == "INVALID_INPUT"
    assert captured.value.path == f"/notes/0/{field}"
