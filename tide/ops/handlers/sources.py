"""Handle source registration, search and release export operations."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from tide.ops.backends import library


def _field(record: object, name: str, default: Any = None) -> Any:
    if isinstance(record, Mapping):
        return record.get(name, default)
    return getattr(record, name, default)


def _source_id(record: object) -> str:
    source_id = _field(record, "source_id", _field(record, "id"))
    if not isinstance(source_id, str) or not source_id:
        raise ValueError("store result is missing a source id")
    return source_id


def _record_path(project: Path, record: object) -> str:
    return str(project / "sources" / f"{_source_id(record)}.json")


def ingest(args: dict[str, Any]) -> dict[str, Any]:
    """Ingest one source and return its stable ID and canonical record path."""
    record = library("store").ingest(args["project"], args["path"], args["metadata"])
    return {
        "source_id": _source_id(record),
        "record": _record_path(args["project"], record),
    }


def _use_permissions(record: object) -> dict[str, Any]:
    provenance = _field(record, "provenance", {})
    rights = provenance.get("rights") if isinstance(provenance, Mapping) else None
    if not isinstance(rights, Mapping):
        rights = {}
    return {
        use: rights.get(use) if rights.get(use) is not None else "unknown"
        for use in ("game", "pack")
    }


def _matches(project: Path, records: list[object]) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    for record in records:
        matches.append(
            {
                "source_id": _source_id(record),
                "tags": list(_field(record, "tags", []) or []),
                "duration_s": _field(record, "duration_s"),
                "pitch_hz": _field(record, "pitch_hz"),
                "use": _use_permissions(record),
                "record": _record_path(project, record),
            }
        )
    return matches


def search(args: dict[str, Any]) -> dict[str, Any]:
    """Search stored sources and expose their rights and record paths."""
    records = library("store").search(
        args["project"],
        query=args.get("query", ""),
        tags=args.get("tags"),
        limit=args.get("limit", 10),
    )
    matches = _matches(args["project"], records)
    return {"matches": matches, "count": len(matches)}


def export(args: dict[str, Any]) -> dict[str, Any]:
    """Export a bank for the selected use, preserving release results and errors."""
    return library("release").export_bank(args["bank"], args["out"], args["use"])


HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "ingest": ingest,
    "search": search,
    "export": export,
}
