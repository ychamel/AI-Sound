"""Transitive parent closure of source records, with dangling and cycle detection."""

from __future__ import annotations

from pathlib import Path
from typing import Any

Doc = dict[str, Any]


def lineage(project: Path, source_ids: list[str]) -> dict[str, Doc]:
    """Verified records for `source_ids` and every ancestor (for `bank.sources`), keyed by id and ordered by id.

    A missing ancestor raises MISSING_SOURCE with the child record path; a cycle raises INVALID_DOCUMENT.
    """
    raise NotImplementedError
