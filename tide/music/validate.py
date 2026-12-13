"""Semantic validation of one score document (schema validity is checked by the caller)."""

from __future__ import annotations

from typing import Any

Doc = dict[str, Any]


def validate_score(score: Doc, *, records: dict[str, Doc], buses: list[str], events: list[str]) -> None:
    """Raise TideError for the first semantic defect; return None when the score is renderable."""
    raise NotImplementedError
