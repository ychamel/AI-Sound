"""Where store files live inside a project (single definition of every path)."""

from __future__ import annotations

import re
from pathlib import Path

SOURCE_ID_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def check_source_id(source_id: str) -> str:
    """Return the id unchanged or raise INVALID_INPUT (path `source_id`)."""
    raise NotImplementedError


def sources_dir(project: Path) -> Path:
    raise NotImplementedError


def wav_path(project: Path, source_id: str) -> Path:
    """`<project>/sources/<source_id>.wav`."""
    raise NotImplementedError


def sidecar_path(project: Path, source_id: str) -> Path:
    """`<project>/sources/<source_id>.json`."""
    raise NotImplementedError


def index_path(project: Path) -> Path:
    """`<project>/.tide/index.sqlite3` (rebuildable)."""
    raise NotImplementedError


def previews_dir(project: Path) -> Path:
    """`<project>/.tide/previews/` (disposable)."""
    raise NotImplementedError
