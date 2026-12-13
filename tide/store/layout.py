"""Where store files live inside a project (single definition of every path)."""

from __future__ import annotations

import re
from pathlib import Path

from tide.common import TideError

SOURCE_ID_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def check_source_id(source_id: str) -> str:
    """Return the id unchanged or raise INVALID_INPUT (path `source_id`)."""
    if not isinstance(source_id, str) or SOURCE_ID_PATTERN.fullmatch(source_id) is None:
        raise TideError(
            "INVALID_INPUT",
            "source_id",
            "expected a lowercase SHA-256 hex digest",
            "Use the 64-character lowercase source id returned by ingest.",
        )
    return source_id


def sources_dir(project: Path) -> Path:
    return Path(project) / "sources"


def wav_path(project: Path, source_id: str) -> Path:
    """`<project>/sources/<source_id>.wav`."""
    return sources_dir(project) / f"{check_source_id(source_id)}.wav"


def sidecar_path(project: Path, source_id: str) -> Path:
    """`<project>/sources/<source_id>.json`."""
    return sources_dir(project) / f"{check_source_id(source_id)}.json"


def index_path(project: Path) -> Path:
    """`<project>/.tide/index.sqlite3` (rebuildable)."""
    return Path(project) / ".tide" / "index.sqlite3"


def previews_dir(project: Path) -> Path:
    """`<project>/.tide/previews/` (disposable)."""
    return Path(project) / ".tide" / "previews"
