"""Read verified records and native audio from checked-in files only (no database, no worker)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tide.common import TideError  # noqa: F401  (documented failure type)

Doc = dict[str, Any]
Native = tuple[int, Any]


def record(project: Path, source_id: str) -> Doc:
    """Return the sidecar after checking the WAV hash equals `source_id` and the sidecar `source_id` matches.

    Missing files raise MISSING_SOURCE, hash or content mismatch raises CHECK_FAILED, both naming the file.
    """
    raise NotImplementedError


def read_native(project: Path, source_id: str) -> Native:
    """`(native_rate, frames x native_channels float array)` after `record` verification."""
    raise NotImplementedError
