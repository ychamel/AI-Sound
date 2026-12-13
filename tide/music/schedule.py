"""Offline scheduling: run authored scene actions through the transport into Decision rows."""

from __future__ import annotations

from typing import Any

Doc = dict[str, Any]


def schedule(music: Doc, initial: Doc, actions: list[Doc], frames: int) -> list[Doc]:
    """Decisions for the level/section/cancel actions in order; other ops are ignored."""
    raise NotImplementedError
