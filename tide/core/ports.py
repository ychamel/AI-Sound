"""Seams to the sibling packages Core consumes (sources store, music), injectable in tests."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

import numpy as np

Doc = dict[str, Any]
Native = tuple[int, np.ndarray]


class SourcePort(Protocol):
    """Reads immutable native masters and their SourceRecords for one project."""

    def record(self, source_id: str) -> Doc: ...

    def read_native(self, source_id: str) -> Native: ...


class MusicPort(Protocol):
    """The tide.music public seam (python.v1.md); C attaches stem asset ids afterwards."""

    def validate_score(self, score: Doc, *, records: dict[str, Doc], buses: list[str], events: list[str]) -> None: ...

    def compile_score(self, score: Doc) -> Doc: ...

    def render_stem(self, score: Doc, stem_id: str, read_source: Callable[[str], Native]) -> np.ndarray: ...

    def schedule(self, music: Doc, initial: Doc, actions: list[Doc], frames: int) -> list[Doc]: ...

    def music_layers(
        self, music: Doc, stems: dict[str, np.ndarray], initial: Doc, decisions: list[Doc], frames: int
    ) -> dict[str, np.ndarray]: ...


@dataclass(frozen=True)
class Ports:
    sources: SourcePort
    music: MusicPort


class _StoreSources:
    """Adapter over tide.store bound to one project root (imported lazily)."""

    def __init__(self, project: Path) -> None:
        self._project = project

    def record(self, source_id: str) -> Doc:
        from tide import store
        return store.record(self._project, source_id)

    def read_native(self, source_id: str) -> Native:
        from tide import store
        return store.read_native(self._project, source_id)


class _TideMusic:
    """Adapter over the tide.music package root (imported lazily)."""

    def validate_score(self, score, *, records, buses, events):
        from tide import music
        return music.validate_score(score, records=records, buses=buses, events=events)

    def compile_score(self, score):
        from tide import music
        return music.compile_score(score)

    def render_stem(self, score, stem_id, read_source):
        from tide import music
        return music.render_stem(score, stem_id, read_source)

    def schedule(self, music_doc, initial, actions, frames):
        from tide import music
        return music.schedule(music_doc, initial, actions, frames)

    def music_layers(self, music_doc, stems, initial, decisions, frames):
        from tide import music
        return music.music_layers(music_doc, stems, initial, decisions, frames)


def default_ports(project: Path) -> Ports:
    """Real sibling packages; construction does no I/O."""
    return Ports(sources=_StoreSources(Path(project)), music=_TideMusic())
