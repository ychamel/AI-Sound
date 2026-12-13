"""Tests for source ingestion, search and export operation handlers."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import tide.ops
from tide.common import TideError
from tide.ops.handlers import sources


def _source_file(tmp_path: Path) -> Path:
    source = tmp_path / "source.wav"
    source.write_bytes(b"source")
    return source


def test_ingest_returns_source_id_and_absolute_record_path(
    fake_libs, project: Path, tmp_path: Path
) -> None:
    envelope = tide.ops.invoke(
        "ingest",
        {
            "project": str(project),
            "path": str(_source_file(tmp_path)),
            "metadata": {
                "tags": ["footstep"],
                "provenance": {"rights": {"game": True, "pack": False}},
            },
        },
    )

    assert envelope["ok"] is True
    assert envelope["result"] == {
        "source_id": "a" * 64,
        "record": str(project / "sources" / f"{'a' * 64}.json"),
    }


def test_ingest_passes_store_errors_through(
    fake_libs, project: Path, tmp_path: Path
) -> None:
    envelope = tide.ops.invoke(
        "ingest",
        {
            "project": str(project),
            "path": str(tmp_path / "missing.wav"),
            "metadata": {},
        },
    )

    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "MISSING_SOURCE"
    assert envelope["error"]["path"] == str(tmp_path / "missing.wav")


def test_search_maps_source_fields_and_rights(
    fake_libs, project: Path, tmp_path: Path
) -> None:
    source = _source_file(tmp_path)
    tide.ops.invoke(
        "ingest",
        {
            "project": str(project),
            "path": str(source),
            "metadata": {
                "tags": ["glass", "bell"],
                "pitch_hz": 440.0,
                "provenance": {"rights": {"game": True, "pack": False}},
            },
        },
    )

    envelope = tide.ops.invoke(
        "search",
        {"project": str(project), "query": "bell", "tags": ["glass"], "limit": 3},
    )

    assert envelope["ok"] is True
    assert envelope["result"] == {
        "matches": [
            {
                "source_id": "a" * 64,
                "tags": ["glass", "bell"],
                "duration_s": 1.0,
                "pitch_hz": 440.0,
                "use": {"game": True, "pack": False},
                "record": str(project / "sources" / f"{'a' * 64}.json"),
            }
        ],
        "count": 1,
    }


def test_search_marks_missing_rights_unknown(
    fake_libs, project: Path, tmp_path: Path
) -> None:
    tide.ops.invoke(
        "ingest",
        {
            "project": str(project),
            "path": str(_source_file(tmp_path)),
            "metadata": {"tags": []},
        },
    )

    envelope = tide.ops.invoke("search", {"project": str(project)})

    assert envelope["ok"] is True
    assert envelope["result"]["matches"][0]["use"] == {
        "game": "unknown",
        "pack": "unknown",
    }


def test_search_passes_store_errors_through(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        raise TideError("BAD_REFERENCE", "/query", "query is invalid")

    monkeypatch.setattr(sources, "library", lambda name: SimpleNamespace(search=fail))

    envelope = tide.ops.invoke("search", {"project": str(project)})

    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "BAD_REFERENCE"
    assert envelope["error"]["path"] == "/query"


def test_export_returns_release_result(fake_libs, tmp_path: Path) -> None:
    envelope = tide.ops.invoke(
        "export",
        {
            "bank": str(tmp_path / "bank.json"),
            "out": str(tmp_path / "out"),
            "use": "game",
        },
    )

    assert envelope["ok"] is True
    assert envelope["result"]["included"] == 1
    assert envelope["result"]["excluded"] == 0
    assert envelope["result"]["report"] == str(
        tmp_path / "out" / "exports" / "game" / "rights.json"
    )


def test_export_passes_rights_blocked_through(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def fail(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise TideError("RIGHTS_BLOCKED", "/use", "source is not licensed for game")

    monkeypatch.setattr(
        sources, "library", lambda name: SimpleNamespace(export_bank=fail)
    )

    envelope = tide.ops.invoke(
        "export",
        {
            "bank": str(tmp_path / "bank.json"),
            "out": str(tmp_path / "out"),
            "use": "game",
        },
    )

    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "RIGHTS_BLOCKED"


def test_use_permissions_read_search_results_and_full_records() -> None:
    from tide.ops.handlers.sources import _use_permissions

    assert _use_permissions({"game": True, "pack": False}) == {
        "game": True,
        "pack": False,
    }
    full_record = {"provenance": {"rights": {"game": False, "pack": True}}}
    assert _use_permissions(full_record) == {"game": False, "pack": True}
    assert _use_permissions({}) == {"game": "unknown", "pack": "unknown"}
