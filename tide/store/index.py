"""Rebuildable SQLite index of records and spectral descriptors (`.tide/index.sqlite3`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

Doc = dict[str, Any]


def sync(project: Path) -> dict[str, int]:
    """Bring the index in line with sidecars on disk. Returns `{added, updated, removed}`.

    Creates the database if absent or unreadable (delete-and-rebuild is always safe). Never touches sources.
    Computes descriptors only for new or changed sources.
    """
    raise NotImplementedError


def rows(project: Path) -> list[Doc]:
    """All indexed rows after `sync`: record fields plus `descriptors` (list of floats)."""
    raise NotImplementedError
