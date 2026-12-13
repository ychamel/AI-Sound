"""Apply resolved decisions to rendered stems without restarting their performance."""

from __future__ import annotations

from typing import Any

import numpy as np

from tide.common import TideError

from .transport import score_position

Doc = dict[str, Any]
Audio = np.ndarray


def _applied(decisions: list[Doc], frames: int) -> list[Doc]:
    """Resolution can occur out of request order across different grids."""
    return sorted(
        (
            r
            for r in decisions
            if r["status"] == "applied" and r["resolved_frame"] < frames
        ),
        key=lambda r: r["resolved_frame"],
    )


def state_at(music: Doc, initial: Doc, decisions: list[Doc], frame: int) -> Doc:
    """Return the level, section and score position after decisions at frame."""
    section_id, level = initial["section"], initial["level"]
    entered = 0
    for row in _applied(decisions, frame + 1):
        if row["kind"] == "section":
            section_id, entered = row["value"], row["resolved_frame"]
        else:
            level = row["value"]
    section = next(s for s in music["sections"] if s["id"] == section_id)
    return {
        "section": section_id,
        "level": level,
        "score_frame": score_position(section, frame - entered),
    }


def _gate(minimum: int, initial: int, levels: list[Doc], frames: int) -> Audio:
    """Evaluate each ramp through the instant the next one takes over."""
    gate = np.empty(frames)
    current = float(initial >= minimum)
    start = 0
    for index, row in enumerate(levels):
        at = row["resolved_frame"]
        gate[start:at] = current
        target = float(row["value"] >= minimum)
        duration = row["fade_frames"]
        stop = (
            levels[index + 1]["resolved_frame"] if index + 1 < len(levels) else frames
        )
        start = min(at + duration, stop)
        if duration:
            slope = (target - current) / duration
            gate[at:start] = current + slope * np.arange(start - at)
            current = (
                current + slope * (start - at) if start < at + duration else target
            )
        else:
            current = target
    gate[start:] = current
    return gate


def _mix_voice(
    output: Audio,
    stem: Audio,
    section: Doc,
    entered: int,
    at: int,
    stop: int,
    gain: Audio | None,
) -> None:
    """Read a contiguous run directly, indexing only when it wraps."""
    pos = score_position(section, at - entered)
    available = section["end_frame"] - pos
    length = stop - at
    if not section["loop"]:
        length = min(length, available)
    if length <= 0:
        return
    if length <= available:
        samples = stem[pos : pos + length]
    else:
        start = section["start_frame"]
        indices = start + (np.arange(length) + pos - start) % (
            section["end_frame"] - start
        )
        samples = stem[indices]
    output[at : at + length] += (
        samples if gain is None else samples * gain[:length, None]
    )


def _performance(
    stem: Audio, sections: dict[str, Doc], initial: str, changes: list[Doc], frames: int
) -> Audio:
    """Mix section spans, carrying instantaneous gains across interrupted fades."""
    output = np.zeros((frames, 2))
    first = changes[0]["resolved_frame"] if changes else frames
    _mix_voice(output, stem, sections[initial], 0, 0, first, None)
    voices = [(sections[initial], 0, 1.0)]
    for index, row in enumerate(changes):
        at, duration = row["resolved_frame"], row["fade_frames"]
        stop = (
            changes[index + 1]["resolved_frame"] if index + 1 < len(changes) else frames
        )
        end = min(at + duration, stop)
        incoming = sections[row["value"]]
        if duration:
            phase = np.arange(end - at) * (np.pi / 2 / duration)
            outgoing = np.cos(phase)
            for section, entered, gain in voices:
                _mix_voice(output, stem, section, entered, at, end, gain * outgoing)
            _mix_voice(output, stem, incoming, at, at, end, np.sin(phase))
        if end < at + duration:
            angle = np.pi / 2 * (end - at) / duration
            voices = [(s, t, g * np.cos(angle)) for s, t, g in voices]
            voices.append((incoming, at, np.sin(angle)))
        else:
            voices = [(incoming, at, 1.0)]
            _mix_voice(output, stem, incoming, at, end, stop, None)
    return output


def music_layers(
    music: Doc, stems: dict[str, Audio], initial: Doc, decisions: list[Doc], frames: int
) -> dict[str, Audio]:
    """Return stereo float32 layers, leaving static gain to the mixer."""
    rows = _applied(decisions, frames)
    levels = [r for r in rows if r["kind"] == "level"]
    changes = [r for r in rows if r["kind"] == "section"]
    sections = {s["id"]: s for s in music["sections"]}
    layers = {}
    for name, spec in music["stems"].items():
        stem = stems.get(name)
        if stem is None or stem.shape != (music["frames"], 2):
            raise TideError(
                "INVALID_INPUT",
                f"stems/{name}",
                f"Missing or incorrectly sized stem {name}",
                "Provide a stereo buffer matching the score length.",
            )
        gate = _gate(spec["min_level"], initial["level"], levels, frames)
        if not gate.any():
            layers[name] = np.zeros((frames, 2), dtype=np.float32)
            continue
        layer = _performance(stem, sections, initial["section"], changes, frames)
        layer *= gate[:, None]
        layers[name] = layer.astype(np.float32)
    return layers
