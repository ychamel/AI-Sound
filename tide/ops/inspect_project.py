"""Inspect authored project events and cue dependencies using file reads only."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tide.common import TideError
from tide.schemas import validate_document


def _read_document(path: Path, kind: str) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise TideError(
            "INVALID_DOCUMENT",
            str(path),
            f"invalid JSON: {error}",
            "Repair the authored JSON file.",
        ) from error
    if not isinstance(document, dict):
        raise TideError(
            "INVALID_DOCUMENT",
            str(path),
            "document must be a JSON object",
            "Use a v1 authoring document object.",
        )
    if document.get("kind") != kind:
        raise TideError(
            "INVALID_DOCUMENT",
            f"{path}#/kind",
            f"expected kind {kind!r}",
            f"Set kind to {kind!r}.",
        )
    validate_document(document, str(path))
    return document


def _load_directory(directory: Path, kind: str) -> dict[str, dict[str, Any]]:
    documents: dict[str, dict[str, Any]] = {}
    if not directory.is_dir():
        return documents
    for path in sorted(directory.glob("*.json")):
        document = _read_document(path, kind)
        document_id = document["id"]
        if document_id in documents:
            raise TideError(
                "INVALID_DOCUMENT",
                str(path),
                f"duplicate {kind} id {document_id!r}",
                "Each authored document must have a unique id.",
            )
        documents[document_id] = document
    return documents


def _event_cues(event: dict[str, Any]) -> list[str]:
    cue_ids = [event[key] for key in ("start_cue_id",) if key in event]
    cue_ids.extend(take["cue_id"] for take in event["takes"])
    if "release_cue_id" in event:
        cue_ids.append(event["release_cue_id"])
    return list(dict.fromkeys(cue_ids))


def inspect_events(project: Path, events: list[str] | None = None) -> dict[str, Any]:
    """Return authored event mappings, missing requested IDs and cue dependencies."""
    project = Path(project)
    if not project.is_dir():
        raise TideError(
            "MISSING_SOURCE",
            str(project),
            "project directory does not exist",
            "Pass a project directory containing palette.json.",
        )
    palette_path = project / "palette.json"
    if not palette_path.is_file():
        raise TideError(
            "MISSING_SOURCE",
            str(palette_path),
            "palette.json is missing",
            "Add a valid palette.json to the project root.",
        )
    palette = _read_document(palette_path, "palette")

    authored_events = _load_directory(project / "events", "event")
    authored_cues = _load_directory(project / "cues", "cue")
    required = list(events) if events is not None else sorted(authored_events)
    present = [event_id for event_id in required if event_id in authored_events]
    missing = [event_id for event_id in required if event_id not in authored_events]

    mappings: list[dict[str, Any]] = []
    used_cues: set[str] = set()
    buses: set[str] = set()
    for event_id in sorted(authored_events):
        event = authored_events[event_id]
        cue_ids = _event_cues(event)
        used_cues.update(cue_ids)
        buses.add(event["bus"])
    for event_id in present:
        event = authored_events[event_id]
        cue_ids = _event_cues(event)
        mappings.append(
            {
                "event_id": event_id,
                "family": event["family"],
                "behavior": event["behavior"],
                "bus": event["bus"],
                "cues": cue_ids,
                "cues_missing": [
                    cue_id for cue_id in cue_ids if cue_id not in authored_cues
                ],
                "takes": len(event["takes"]),
            }
        )

    return {
        "project_id": palette["id"],
        "events": {"present": present, "missing": missing},
        "mappings": mappings,
        "buses": sorted(buses),
        "unmapped_cues": sorted(set(authored_cues) - used_cues),
        "summary": {
            "required": len(required),
            "present": len(present),
            "missing": len(missing),
        },
    }
