"""Expand placed motifs into deterministic absolute note events."""

from __future__ import annotations

from typing import Any

from tide.common import TideError
from tide.music.clock import tick_to_frame
from tide.music.harmony import chord_at, resolve_pitch

Doc = dict[str, Any]


def _score_path(score: Doc, pointer: str) -> str:
    return f"score:{score.get('id', '?')}#{pointer}"


def _section_at(score: Doc, tick: int) -> str | None:
    for section in score.get("sections", []):
        if section["start_tick"] <= tick < section["end_tick"]:
            return section["id"]
    return None


def stem_notes(score: Doc, stem_id: str) -> list[Doc]:
    """Expand a stem's placed motifs into ordered note events with absolute timing and pitch."""
    stems = score.get("stems", {})
    if stem_id not in stems:
        raise TideError(
            "BAD_REFERENCE",
            _score_path(score, f"/stems/{stem_id}"),
            f"unknown stem {stem_id!r}",
            "Use an id from the score's stems object.",
        )

    notes: list[Doc] = []
    motifs = score.get("motifs", {})
    for part_index, part in enumerate(stems[stem_id].get("parts", [])):
        motif_id = part["motif"]
        if motif_id not in motifs:
            raise TideError(
                "BAD_REFERENCE",
                _score_path(score, f"/stems/{stem_id}/parts/{part_index}/motif"),
                f"unknown motif {motif_id!r}",
                "Use an id from the score's motifs object.",
            )
        placement_tick = part["tick"]
        transpose_st = part.get("transpose_st", 0)
        for note_index, motif_note in enumerate(motifs[motif_id].get("notes", [])):
            tick = placement_tick + motif_note["tick"]
            frame = tick_to_frame(score, tick)
            duration_frames = (
                tick_to_frame(score, tick + motif_note["duration_ticks"]) - frame
            )
            notes.append(
                {
                    "frame": frame,
                    "tick": tick,
                    "duration_frames": duration_frames,
                    "midi": resolve_pitch(
                        chord_at(score, tick), motif_note["degree"], transpose_st
                    ),
                    "velocity": motif_note["velocity"],
                    "articulation": motif_note["articulation"],
                    "instrument": part["instrument"],
                    "section": _section_at(score, tick),
                    "gain_db": part.get("gain_db", 0),
                    "part_index": part_index,
                    "note_index": note_index,
                }
            )

    notes.sort(key=lambda note: (note["frame"], note["part_index"], note["note_index"]))
    return notes
