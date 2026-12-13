"""Shared musical transport: quantized level/section requests, cancellation, pause and seek."""

from __future__ import annotations

from typing import Any

Doc = dict[str, Any]


class MusicTransport:
    """Deterministic transport state machine; the reference rule that Godot mirrors."""

    def __init__(self, music: Doc, initial: Doc) -> None:
        raise NotImplementedError

    @property
    def frame(self) -> int: raise NotImplementedError

    @property
    def paused(self) -> bool: raise NotImplementedError

    def advance(self, frames: int) -> None:
        """Wall-clock frames elapse; the transport moves only while running. Applies due decisions."""
        raise NotImplementedError

    def request_level(self, level: int) -> None: raise NotImplementedError

    def request_section(self, section: str) -> None: raise NotImplementedError

    def cancel(self, target: str) -> None: raise NotImplementedError

    def pause(self) -> None: raise NotImplementedError

    def resume(self) -> None: raise NotImplementedError

    def seek(self, frame: int) -> None:
        """Rebuild state at `frame` by replaying recorded requests; later history is discarded."""
        raise NotImplementedError

    def state(self) -> Doc:
        """{frame, section, level, score_frame, pending: [Decision]} at the current frame."""
        raise NotImplementedError

    def decisions(self) -> list[Doc]:
        """All Decision rows so far in request order."""
        raise NotImplementedError
