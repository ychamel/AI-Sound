"""Expand a stem's placed motifs into absolute note events (frames, MIDI pitch, articulation)."""

from __future__ import annotations

from typing import Any

Doc = dict[str, Any]


def stem_notes(score: Doc, stem_id: str) -> list[Doc]:
    """Ordered by frame then part order. Each: {frame, tick, duration_frames, midi, velocity, articulation,
    instrument, section, part_index, note_index}; velocity includes the placement gain? No: gain_db is separate."""
    raise NotImplementedError
