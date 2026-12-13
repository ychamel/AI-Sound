"""Shared musical transport for quantized requests, cancellation, pause and seek."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from typing import Any

from tide.common import TideError

Doc = dict[str, Any]


def score_position(section: Doc, elapsed: int, *, cap: bool = True) -> int:
    """Leave non-looping positions uncapped when searching for future boundaries."""
    start, end = section["start_frame"], section["end_frame"]
    if section["loop"]:
        return start + elapsed % (end - start)
    return min(start + elapsed, end) if cap else start + elapsed


class MusicTransport:
    """Deterministic transport state machine shared with offline scheduling."""

    def __init__(self, music: Doc, initial: Doc) -> None:
        self._music = music
        self._sections = {s["id"]: s for s in music["sections"]}
        self._transitions = {(t["from"], t["to"]): t for t in music["transitions"]}
        self._initial = dict(initial)
        self._paused = False
        self._reset()

    def _reset(self) -> None:
        self._frame = self._entered = 0
        self._spent = -1
        self._current = self._initial.copy()
        self._history: list[tuple[int, str, Any]] = []
        self._pending: dict[str, Doc] = {}
        self._rows: list[Doc] = []

    @property
    def frame(self) -> int:
        return self._frame

    @property
    def paused(self) -> bool:
        return self._paused

    def _set_due(self, row: Doc, quantize: str) -> None:
        if quantize == "now":
            row["due_frame"] = self.frame
            return
        section = self._sections[self._current["section"]]
        pos = score_position(section, self.frame - self._entered, cap=False)
        grid = self._music[quantize + "s"]
        search = bisect_right if self._spent == self.frame else bisect_left
        index = search(grid, pos)
        if index < len(grid) and grid[index] <= section["end_frame"]:
            row["due_frame"] = self.frame + grid[index] - pos
        else:
            row.pop("due_frame", None)

    def _advance_to(self, end: int) -> None:
        # Snapshot all ties before recalculating future work in a new section.
        while True:
            due = min(
                (r["due_frame"] for r in self._pending.values() if "due_frame" in r),
                default=None,
            )
            if due is None or due > end:
                self._frame = end
                return
            self._frame = self._spent = due
            ready = [k for k, r in self._pending.items() if r.get("due_frame") == due]
            for kind in ready:
                row = self._pending.pop(kind)
                row.update(status="applied", resolved_frame=due)
                self._current[kind] = row["value"]
            if "section" in ready:
                self._entered = due
                if "level" in self._pending:
                    self._set_due(self._pending["level"], self._music["level_quantize"])

    def advance(self, frames: int) -> None:
        """Apply work due through the new transport frame unless paused."""
        if frames < 0:
            raise TideError(
                "INVALID_INPUT", "frames", "Negative advance", "Use seek to rewind."
            )
        if not self.paused:
            self._advance_to(self.frame + frames)

    def _record(self, kind: str, value: Any) -> None:
        self._history.append((self.frame, kind, value))
        target = value if kind == "cancel" else kind
        pending = self._pending.get(target)
        if pending is not None:
            if kind != "cancel" and pending["value"] == value:
                return
            pending.update(status="cancelled", resolved_frame=self.frame)
            del self._pending[target]
        if kind == "cancel" or self._current[kind] == value:
            return

        quantize = self._music["level_quantize"]
        transition: Doc = {}
        if kind == "section":
            transition = self._transitions.get((self._current["section"], value), {})
            quantize = transition.get("quantize", "bar")
        row: Doc = {
            "kind": kind,
            "value": value,
            "request_frame": self.frame,
            "status": "pending",
            "fade_frames": transition.get("fade_frames", self._music["fade_frames"]),
        }
        if transition.get("stinger_event_id") is not None:
            row["stinger_event_id"] = transition["stinger_event_id"]
        self._set_due(row, quantize)
        self._rows.append(row)
        self._pending[kind] = row
        self._advance_to(self.frame)

    def request_level(self, level: int) -> None:
        """Queue a level change on the score's level grid."""
        if type(level) is not int or not 0 <= level <= 2:
            raise TideError(
                "INVALID_INPUT", "level", f"Invalid level {level}", "Choose 0, 1 or 2."
            )
        self._record("level", level)

    def request_section(self, section: str) -> None:
        """Queue a transition from the currently playing section."""
        if section not in self._sections:
            raise TideError(
                "BAD_REFERENCE",
                "section",
                f"Unknown section {section}",
                "Use a section ID from the score.",
            )
        self._record("section", section)

    def cancel(self, target: str) -> None:
        """Clear the outstanding request of the selected kind."""
        if target not in ("level", "section"):
            raise TideError(
                "INVALID_INPUT",
                "target",
                f"Unknown target {target}",
                "Choose level or section.",
            )
        self._record("cancel", target)

    def pause(self) -> None:
        """Freeze the transport clock."""
        self._paused = True

    def resume(self) -> None:
        """Allow wall time to advance the transport again."""
        self._paused = False

    def seek(self, frame: int) -> None:
        """Replay requests through frame, discarding later history even when paused."""
        if frame < 0:
            raise TideError(
                "INVALID_INPUT", "frame", "Negative seek", "Use a nonnegative frame."
            )
        history = self._history
        self._reset()
        for at, kind, value in history:
            if at > frame:
                break
            self._advance_to(at)
            self._record(kind, value)
        self._advance_to(frame)

    def state(self) -> Doc:
        """Snapshot the transport and pending decisions in request order."""
        section = self._sections[self._current["section"]]
        return {
            "frame": self.frame,
            "section": section["id"],
            "level": self._current["level"],
            "score_frame": score_position(section, self.frame - self._entered),
            "pending": [row.copy() for row in self._pending.values()],
        }

    def decisions(self) -> list[Doc]:
        """Snapshot all decisions in request order."""
        return [row.copy() for row in self._rows]
