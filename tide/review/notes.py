"""Store and normalize review notes beside review artifacts."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from threading import Lock
from typing import Any

from tide.common.errors import TideError
from tide.common.hashing import digest

Doc = dict[str, Any]

_SAVE_LOCK = Lock()
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_NOTE_FIELDS = {
    "id",
    "frame",
    "profile",
    "layer",
    "text",
    "author",
    "kind",
    "audio_sha256",
}


def _document_error(path: Path, message: str) -> TideError:
    return TideError(
        "INVALID_DOCUMENT", str(path), message, "Repair or remove the notes file."
    )


def _validate_stored_notes(path: Path, notes: object) -> list[Doc]:
    if not isinstance(notes, list):
        raise _document_error(path, "notes must be a list")

    seen_ids: set[str] = set()
    checked: list[Doc] = []
    for index, note in enumerate(notes):
        location = f"{path}#/notes/{index}"
        if not isinstance(note, dict):
            raise _document_error(path, f"{location} must be an object")
        unknown = set(note) - _NOTE_FIELDS
        if unknown:
            field = min(unknown)
            raise _document_error(path, f"{location}/{field} is not supported")

        required = {"id", "frame", "profile", "text", "author", "kind", "audio_sha256"}
        missing = required - set(note)
        if missing:
            field = min(missing)
            raise _document_error(path, f"{location}/{field} is required")
        if not isinstance(note["id"], str) or not note["id"]:
            raise _document_error(path, f"{location}/id must be a non-empty string")
        if note["id"] in seen_ids:
            raise _document_error(path, f"{location}/id must be unique")
        seen_ids.add(note["id"])
        if (
            isinstance(note["frame"], bool)
            or not isinstance(note["frame"], int)
            or note["frame"] < 0
        ):
            raise _document_error(
                path, f"{location}/frame must be a non-negative integer"
            )
        if note["profile"] not in ("A", "B"):
            raise _document_error(path, f"{location}/profile must be A or B")
        if "layer" in note and (
            not isinstance(note["layer"], str) or not note["layer"]
        ):
            raise _document_error(path, f"{location}/layer must be a non-empty string")
        if not isinstance(note["text"], str) or not note["text"].strip():
            raise _document_error(path, f"{location}/text must be non-empty")
        if not isinstance(note["author"], str) or not note["author"].strip():
            raise _document_error(path, f"{location}/author must be non-empty")
        if note["kind"] not in ("listener", "critique"):
            raise _document_error(path, f"{location}/kind must be listener or critique")
        if note["kind"] == "critique" and note["author"] == "listener":
            raise _document_error(
                path, f"{location}/author must identify a critique author"
            )
        if not isinstance(note["audio_sha256"], str) or not _SHA256_RE.fullmatch(
            note["audio_sha256"]
        ):
            raise _document_error(
                path, f"{location}/audio_sha256 must be a SHA-256 digest"
            )
        checked.append(dict(note))
    return checked


def _revision(notes: list[Doc]) -> str:
    return digest(notes)[:12]


def load_notes(path: Path) -> Doc:
    """Read and validate the version 1 notes document, or return its absent state."""
    path = Path(path)
    if not path.exists():
        return {"version": 1, "revision": "0", "notes": []}
    try:
        raw = path.read_text(encoding="utf-8")
        value = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        if isinstance(exc, OSError):
            raise TideError(
                "IO_ERROR", str(path), str(exc), "Check access to the notes file."
            ) from exc
        raise _document_error(path, "notes file must contain valid UTF-8 JSON") from exc
    if (
        not isinstance(value, dict)
        or set(value) != {"version", "notes"}
        or isinstance(value.get("version"), bool)
        or value.get("version") != 1
    ):
        raise _document_error(path, "expected a version 1 notes document")
    notes = _validate_stored_notes(path, value.get("notes"))
    return {"version": 1, "revision": _revision(notes), "notes": notes}


def _write_notes(path: Path, notes: list[Doc]) -> None:
    payload = json.dumps(
        {"version": 1, "notes": notes},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    temporary: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
        )
        with os.fdopen(descriptor, "wb") as output:
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    except OSError as exc:
        raise TideError(
            "IO_ERROR", str(path), str(exc), "Check access to the review directory."
        ) from exc
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass
            except OSError:
                pass


def save_notes(path: Path, notes: list[Doc], base_revision: str) -> Doc:
    """Validate and atomically replace notes if their current revision matches."""
    path = Path(path)
    if not isinstance(base_revision, str):
        raise TideError(
            "INVALID_INPUT", "/notes/base_revision", "base_revision must be a string"
        )
    checked = _validate_stored_notes(path, notes)
    with _SAVE_LOCK:
        current = load_notes(path)
        if current["revision"] != base_revision:
            raise TideError(
                "NOTES_CONFLICT",
                "/notes/base_revision",
                "notes changed since they were read",
                "Reload the current notes and retry.",
            )
        try:
            _write_notes(path, checked)
        except TideError:
            raise
        except OSError as exc:
            raise TideError(
                "IO_ERROR", str(path), str(exc), "Check access to the review directory."
            ) from exc
    return {"version": 1, "revision": _revision(checked), "notes": checked}


def ensure_notes(review_json: Path) -> Path:
    """Create the adjacent empty notes document when it does not exist."""
    notes_path = Path(review_json).parent / "notes.json"
    with _SAVE_LOCK:
        if not notes_path.exists():
            _write_notes(notes_path, [])
    return notes_path


def _input_error(index: int, field: str, message: str) -> TideError:
    path = f"/notes/{index}/{field}" if field else f"/notes/{index}"
    return TideError(
        "INVALID_INPUT", path, message, "Correct the indicated note field."
    )


def normalize_note(
    note: object,
    *,
    frames: int,
    profiles: Mapping[str, Any],
    layers: Sequence[str],
    audio_hash_of: Callable[[str], str],
) -> Doc:
    """Validate one submitted note and fill its stable id and audio identity."""
    if not isinstance(note, Mapping):
        raise _input_error(0, "", "note must be an object")
    index_value = note.get("_position", 0)
    index = (
        index_value
        if isinstance(index_value, int) and not isinstance(index_value, bool)
        else 0
    )
    unknown = set(note) - _NOTE_FIELDS - {"_position"}
    if unknown:
        field = min(unknown)
        raise _input_error(index, field, "field is not supported")

    frame = note.get("frame")
    if (
        isinstance(frame, bool)
        or not isinstance(frame, int)
        or not 0 <= frame <= frames
    ):
        raise _input_error(
            index, "frame", f"frame must be an integer from 0 through {frames}"
        )
    profile = note.get("profile")
    if (
        not isinstance(profile, str)
        or profile not in profiles
        or profile not in ("A", "B")
    ):
        raise _input_error(
            index, "profile", "profile must name an available A or B profile"
        )
    profile_doc = profiles[profile]
    if not isinstance(profile_doc, Mapping):
        raise TideError(
            "INVALID_DOCUMENT", "/profiles", f"profile {profile} must be an object"
        )
    profile_layers = profile_doc.get("layers", {})
    if not isinstance(profile_layers, Mapping):
        raise TideError(
            "INVALID_DOCUMENT",
            f"/profiles/{profile}/layers",
            "layers must be an object",
        )

    layer = note.get("layer")
    if "layer" in note and (
        not isinstance(layer, str) or layer not in layers or layer not in profile_layers
    ):
        raise _input_error(index, "layer", "layer must name an available layer")
    text_value = note.get("text")
    if not isinstance(text_value, str) or not text_value.strip():
        raise _input_error(index, "text", "text must be non-empty")
    author = note.get("author")
    if not isinstance(author, str) or not author.strip():
        raise _input_error(index, "author", "author must be non-empty")
    kind = note.get("kind")
    if kind not in ("listener", "critique"):
        raise _input_error(index, "kind", "kind must be listener or critique")
    if kind == "critique" and author == "listener":
        raise _input_error(
            index,
            "author",
            "critique notes must identify an author other than listener",
        )

    output: Doc = {
        "frame": frame,
        "profile": profile,
        "text": text_value,
        "author": author,
        "kind": kind,
    }
    if layer is not None:
        output["layer"] = layer

    note_id = note.get("id")
    if "id" in note:
        if not isinstance(note_id, str) or not note_id:
            raise _input_error(index, "id", "id must be a non-empty string")
        output["id"] = note_id
    else:
        identity = "|".join(
            (str(frame), profile, layer or "", text_value, author, kind, str(index))
        )
        output["id"] = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:10]

    audio_sha256 = note.get("audio_sha256")
    if "audio_sha256" not in note:
        audio_source = (
            profile_layers[layer] if layer is not None else profile_doc.get("mix")
        )
        if not isinstance(audio_source, str) or not audio_source:
            raise TideError(
                "INVALID_DOCUMENT",
                f"/profiles/{profile}",
                "profile audio path is missing",
            )
        audio_sha256 = audio_hash_of(audio_source)
    if not isinstance(audio_sha256, str) or not _SHA256_RE.fullmatch(audio_sha256):
        raise _input_error(
            index, "audio_sha256", "audio_sha256 must be a SHA-256 digest"
        )
    output["audio_sha256"] = audio_sha256
    return output
