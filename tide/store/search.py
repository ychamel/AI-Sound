"""Search over the index: text, tags and descriptor similarity."""

from __future__ import annotations

from pathlib import Path
from typing import Any

Doc = dict[str, Any]


def search(project: Path, query: str = "", tags: list[str] | None = None, limit: int = 10, *, like: str | None = None) -> list[Doc]:
    """Ranked matches, best first. Every entry in `tags` must be present. `query` matches tags, prompt, origin and holder tokens.

    With `like=<source_id>` (additive) rank by descriptor distance. Result item:
    `{source_id, tags, duration_s, pitch_hz, game, pack, record, score}` where `record` is the absolute sidecar path
    and `game`/`pack` are the rights values. Syncs the index first. `limit` < 1 raises INVALID_INPUT.
    """
    raise NotImplementedError
