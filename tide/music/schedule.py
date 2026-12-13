"""Offline scheduling: run authored scene actions through the transport into Decision rows."""

from __future__ import annotations

from typing import Any

from .transport import MusicTransport

Doc = dict[str, Any]


def schedule(music: Doc, initial: Doc, actions: list[Doc], frames: int) -> list[Doc]:
    """Decisions for the level/section/cancel actions in order; other ops are ignored."""
    transport = MusicTransport(music, initial)
    for action in actions:
        op = action["op"]
        if op not in ("level", "section", "cancel") or action["frame"] >= frames:
            continue
        transport.advance(action["frame"] - transport.frame)
        if op == "level":
            transport.request_level(action["level"])
        elif op == "section":
            transport.request_section(action["section"])
        else:
            transport.cancel(action["target"])
    if frames > 0:
        transport.advance(frames - 1 - transport.frame)
    return transport.decisions()
