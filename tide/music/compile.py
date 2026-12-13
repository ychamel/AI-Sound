"""Compile a validated score into the bank `Music` document (without stem asset IDs)."""

from __future__ import annotations

from typing import Any

Doc = dict[str, Any]


def compile_score(score: Doc) -> Doc:
    """Frames, tempo frames, beat/bar arrays, sections, transitions and stem routing as plain JSON."""
    raise NotImplementedError
