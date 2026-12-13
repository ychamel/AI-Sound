"""Render one stem of a score to the full-length common 48 kHz stereo buffer."""

from __future__ import annotations

from collections.abc import Callable
from math import gcd
from typing import Any

import numpy as np
from scipy.signal import resample_poly

from tide.common import SAMPLE_RATE, TideError, digest
from tide.music.clock import tick_to_frame
from tide.music.instruments import render_note
from tide.music.notes import stem_notes

Doc = dict[str, Any]
Audio = np.ndarray
Native = tuple[int, np.ndarray]
_FADE_FRAMES = 480


def _performance(take: Doc, read_source: Callable[[str], Native]) -> Audio:
    """Resample just the native crop and round its delivery length half up."""
    rate, master = read_source(take["source_id"])
    crop = master[take["start_native"] : take["end_native"]]
    divisor = gcd(SAMPLE_RATE, rate)
    up, down = SAMPLE_RATE // divisor, rate // divisor
    length = (len(crop) * up + down // 2) // down
    audio = resample_poly(crop, up, down, axis=0)
    if len(audio) < length:
        return np.pad(audio, ((0, length - len(audio)), (0, 0)))
    return audio[:length]


def _mix(section: Audio, offset: int, audio: Audio, loop: bool) -> None:
    """Add one contribution, broadcasting mono across both output channels."""
    remaining = len(section) - offset
    if not loop and len(audio) > remaining:
        # Fade only the truncated contribution, even if it starts inside the fade.
        audio = audio[:remaining]
        count = min(remaining, _FADE_FRAMES)
        ramp = np.arange(count - 1, -1, -1) / (_FADE_FRAMES - 1)
        audio[-count:] *= ramp[:, None]

    while len(audio):
        count = min(len(audio), len(section) - offset)
        section[offset : offset + count] += audio[:count]
        audio = audio[count:]
        offset = 0


def render_stem(
    score: Doc, stem_id: str, read_source: Callable[[str], Native]
) -> Audio:
    """Render aligned stereo audio with placement gains, leaving stem gain to the bank."""
    notes = stem_notes(score, stem_id)
    output = np.zeros(
        (tick_to_frame(score, score["length_ticks"]), 2), dtype=np.float32
    )
    sections = [
        (
            tick_to_frame(score, section["start_tick"]),
            tick_to_frame(score, section["end_tick"]),
            section["loop"],
        )
        for section in score["sections"]
    ]

    def place(frame: int, audio: Audio, gain_db: float) -> None:
        for start, end, loop in sections:
            if start <= frame < end:
                scaled = audio * (10 ** (gain_db / 20))
                _mix(output[start:end], frame - start, scaled, loop)
                return
        raise TideError(
            "INVALID_DOCUMENT",
            f"score:{score['id']}#/sections",
            f"No section contains frame {frame}.",
            "Cover every placement with a score section.",
        )

    for note in notes:
        key = [score["seed"], stem_id, note["part_index"], note["note_index"]]
        audio = render_note(
            score["instruments"][note["instrument"]],
            midi=note["midi"],
            velocity=note["velocity"],
            duration_frames=note["duration_frames"],
            articulation=note["articulation"],
            seed=int(digest(key)[:8], 16),
            read_source=read_source,
        )
        place(note["frame"], audio, note["gain_db"])

    for take in score["stems"][stem_id].get("performances", []):
        frame = tick_to_frame(score, take["tick"])
        place(frame, _performance(take, read_source), take.get("gain_db", 0))
    return output
