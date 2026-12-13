"""Compile a validated score into the bank `Music` document (without stem asset IDs)."""

from __future__ import annotations

from typing import Any

from tide.common import PPQ
from tide.music.clock import grid_ticks, tick_to_frame

Doc = dict[str, Any]


def _number(value: float) -> int | float:
    """Keep JSON numbers as plain Python primitives."""
    if isinstance(value, int):
        return int(value)
    return float(value)


def compile_score(score: Doc) -> Doc:
    """Frames, tempo frames, beat/bar arrays, sections, transitions and stem routing as plain JSON."""
    tempo = [
        {
            "tick": int(segment["tick"]),
            "bpm": _number(segment["bpm"]),
            "frame": int(tick_to_frame(score, segment["tick"])),
        }
        for segment in score["tempo"]
    ]
    sections = [
        {
            "id": str(section["id"]),
            "start_frame": int(tick_to_frame(score, section["start_tick"])),
            "end_frame": int(tick_to_frame(score, section["end_tick"])),
            "loop": bool(section["loop"]),
        }
        for section in score["sections"]
    ]
    transitions = []
    for transition in score["transitions"]:
        compiled = {
            "from": str(transition["from"]),
            "to": str(transition["to"]),
            "quantize": str(transition["quantize"]),
            "fade_frames": int(transition["fade_frames"]),
        }
        if "stinger_event_id" in transition:
            compiled["stinger_event_id"] = str(transition["stinger_event_id"])
        transitions.append(compiled)
    stems = {
        str(stem_id): {
            "bus": str(stem["bus"]),
            "gain_db": _number(stem.get("gain_db", 0)),
            "min_level": int(stem["min_level"]),
        }
        for stem_id, stem in score["stems"].items()
    }
    return {
        "id": str(score["id"]),
        "frames": int(tick_to_frame(score, score["length_ticks"])),
        "ppq": PPQ,
        "meter": [int(value) for value in score["meter"]],
        "tempo": tempo,
        "beats": [
            int(tick_to_frame(score, tick)) for tick in grid_ticks(score, "beat")
        ],
        "bars": [int(tick_to_frame(score, tick)) for tick in grid_ticks(score, "bar")],
        "sections": sections,
        "transitions": transitions,
        "level_quantize": str(score["level_quantize"]),
        "fade_frames": int(score["fade_frames"]),
        "stems": stems,
    }
