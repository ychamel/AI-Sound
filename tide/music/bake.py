"""Reproducible native sources for the Tide Gate score: a 96 kHz bell note and a baked performance."""

from __future__ import annotations

from pathlib import Path
from typing import Any

Doc = dict[str, Any]

BAKES: dict[str, Doc] = {}


def bake_sources(sources_dir: Path) -> dict[str, str]:
    """Write `<sha256>.wav` plus its SourceRecord `<sha256>.json` per bake; return {name: source_id}."""
    raise NotImplementedError


def main(argv: list[str] | None = None) -> int:
    """`python -m tide.music.bake <project>` bakes into <project>/sources."""
    raise NotImplementedError
