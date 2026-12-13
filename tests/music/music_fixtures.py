"""Small deterministic score, music and source builders shared by the music tests."""

from __future__ import annotations

import copy
from typing import Any

import numpy as np

Doc = dict[str, Any]

BAR = 120_000  # frames per bar at 96 BPM 4/4, 48 kHz
BEAT = 30_000
BAR_TICKS = 3_840
SID_SAMPLE = "a1" * 32  # native bell sample used by the sampler patch
SID_PERF = "b2" * 32  # native performance placed on the crest stem
SAMPLE_RATE_NATIVE = 96_000
SID_44K = "d4" * 32  # 44.1 kHz take with an awkward length (no whole-frame ratio)


def base_score() -> Doc:
    """12 bars, 96 BPM 4/4: `shore` (8 bars) and `beyond` (4 bars), stems score/pulse/crest."""
    return {
        "version": 1,
        "kind": "score",
        "id": "causeway",
        "seed": 7,
        "ppq": 960,
        "meter": [4, 4],
        "tempo": [{"tick": 0, "bpm": 96}],
        "length_ticks": 12 * BAR_TICKS,
        "harmony": [
            {"tick": 0, "root_midi": 50, "intervals": [0, 3, 7, 10]},
            {"tick": 4 * BAR_TICKS, "root_midi": 46, "intervals": [0, 4, 7, 11]},
            {"tick": 8 * BAR_TICKS, "root_midi": 52, "intervals": [0, 4, 7, 11]},
        ],
        "instruments": {
            "harp": {"patch": "pluck", "settings": {"decay_s": 1.6}},
            "drone": {"patch": "pad"},
            "bronze": {"patch": "bronze"},
            "thump": {"patch": "sub"},
        },
        "motifs": {
            "theme": {
                "ticks": 2 * BAR_TICKS,
                "notes": [
                    {
                        "tick": 0,
                        "duration_ticks": 960,
                        "degree": 0,
                        "velocity": 0.8,
                        "articulation": "normal",
                    },
                    {
                        "tick": 960,
                        "duration_ticks": 960,
                        "degree": 2,
                        "velocity": 0.6,
                        "articulation": "soft",
                    },
                    {
                        "tick": 1920,
                        "duration_ticks": 1920,
                        "degree": 1,
                        "velocity": 0.7,
                        "articulation": "normal",
                    },
                    {
                        "tick": 4320,
                        "duration_ticks": 960,
                        "degree": 3,
                        "velocity": 0.7,
                        "articulation": "legato",
                    },
                ],
            },
            "beat": {
                "ticks": BAR_TICKS,
                "notes": [
                    {
                        "tick": 0,
                        "duration_ticks": 480,
                        "degree": 0,
                        "velocity": 1.0,
                        "articulation": "accent",
                    },
                    {
                        "tick": 1920,
                        "duration_ticks": 480,
                        "degree": 0,
                        "velocity": 0.7,
                        "articulation": "staccato",
                    },
                ],
            },
            "hold": {
                "ticks": BAR_TICKS,
                "notes": [
                    {
                        "tick": 0,
                        "duration_ticks": BAR_TICKS,
                        "degree": 0,
                        "velocity": 0.5,
                        "articulation": "legato",
                    },
                ],
            },
        },
        "stems": {
            "score": {
                "bus": "music",
                "min_level": 0,
                "gain_db": 0,
                "parts": (
                    [
                        {"tick": t, "motif": "theme", "instrument": "harp"}
                        for t in (0, 4 * BAR_TICKS, 8 * BAR_TICKS)
                    ]
                    + [
                        {
                            "tick": b * BAR_TICKS,
                            "motif": "hold",
                            "instrument": "drone",
                            "gain_db": -9,
                        }
                        for b in range(12)
                    ]
                ),
                "performances": [],
            },
            "pulse": {
                "bus": "music",
                "min_level": 1,
                "gain_db": -3,
                "parts": [
                    {"tick": b * BAR_TICKS, "motif": "beat", "instrument": "thump"}
                    for b in range(12)
                ],
                "performances": [],
            },
            "crest": {
                "bus": "music",
                "min_level": 2,
                "gain_db": -6,
                "parts": [
                    {
                        "tick": 2 * BAR_TICKS,
                        "motif": "theme",
                        "instrument": "bronze",
                        "transpose_st": 12,
                        "gain_db": -6,
                    }
                ],
                "performances": [],
            },
        },
        "sections": [
            {"id": "shore", "start_tick": 0, "end_tick": 8 * BAR_TICKS, "loop": True},
            {
                "id": "beyond",
                "start_tick": 8 * BAR_TICKS,
                "end_tick": 12 * BAR_TICKS,
                "loop": True,
            },
        ],
        "transitions": [
            {
                "from": "shore",
                "to": "beyond",
                "quantize": "bar",
                "fade_frames": 24000,
                "stinger_event_id": "arrival",
            },
            {"from": "beyond", "to": "shore", "quantize": "bar", "fade_frames": 24000},
        ],
        "level_quantize": "bar",
        "fade_frames": 2400,
    }


def source_record(source_id: str, rate: int, frames: int, channels: int = 1) -> Doc:
    return {
        "version": 1,
        "source_id": source_id,
        "sample_rate": rate,
        "channels": channels,
        "frames": frames,
        "duration_s": frames / rate,
        "tags": [],
        "pitch_hz": None,
        "parents": [],
        "provenance": {
            "kind": "synthesis",
            "origin": "test fixture",
            "input_hashes": [],
            "settings": {},
            "tools": {},
            "rights": {
                "holder": "test",
                "license": "test",
                "evidence": ["test"],
                "game": "allow",
                "pack": "allow",
                "attribution": "",
            },
        },
    }


def records() -> dict[str, Doc]:
    return {
        SID_SAMPLE: source_record(SID_SAMPLE, SAMPLE_RATE_NATIVE, SAMPLE_RATE_NATIVE),
        SID_PERF: source_record(SID_PERF, SAMPLE_RATE_NATIVE, 4 * SAMPLE_RATE_NATIVE),
        SID_44K: source_record(SID_44K, 44_100, 44_100),
    }


BUSES = ["master", "music", "ambience", "foley", "signal", "ui"]
EVENTS = ["arrival", "footstep"]


def with_sampler_and_performance(score: Doc) -> Doc:
    """Add a sampler instrument on SID_SAMPLE and a 1-second performance on the crest stem."""
    out = copy.deepcopy(score)
    out["instruments"]["bell"] = {
        "patch": "sampler",
        "source_id": SID_SAMPLE,
        "root_midi": 60,
    }
    out["stems"]["crest"]["performances"] = [
        {
            "source_id": SID_PERF,
            "start_native": 0,
            "end_native": SAMPLE_RATE_NATIVE,
            "tick": 3 * BAR_TICKS,
            "gain_db": -6,
        }
    ]
    return out


def native_sources() -> dict[str, tuple[int, np.ndarray]]:
    """SID_SAMPLE: 1 kHz + 30 kHz tones at 96 kHz. SID_PERF: a Gaussian click at native frame 10000 then silence."""
    t = np.arange(SAMPLE_RATE_NATIVE) / SAMPLE_RATE_NATIVE
    tones = (
        0.4 * np.sin(2 * np.pi * 1000 * t) + 0.4 * np.sin(2 * np.pi * 30000 * t)
    ).astype(np.float32)
    perf = np.zeros(4 * SAMPLE_RATE_NATIVE, np.float32)
    n = np.arange(-200, 201)
    perf[10_000 - 200 : 10_000 + 201] = (0.8 * np.exp(-0.5 * (n / 30.0) ** 2)).astype(
        np.float32
    )
    flat = np.full(44_100, 0.5, np.float32)
    return {
        SID_SAMPLE: (SAMPLE_RATE_NATIVE, tones[:, None]),
        SID_PERF: (SAMPLE_RATE_NATIVE, perf[:, None]),
        SID_44K: (44_100, flat[:, None]),
    }


def read_source(source_id: str):
    return native_sources()[source_id]


def hand_music(
    *,
    level_quantize: str = "bar",
    shore_to_beyond: str = "bar",
    beyond_loop: bool = True,
) -> Doc:
    """Compiled-music document written by hand (bars/beats are exact at 96 BPM) for transport tests."""
    frames = 12 * BAR
    return {
        "id": "causeway",
        "frames": frames,
        "ppq": 960,
        "meter": [4, 4],
        "tempo": [{"tick": 0, "bpm": 96, "frame": 0}],
        "beats": list(range(0, frames + 1, BEAT)),
        "bars": list(range(0, frames + 1, BAR)),
        "sections": [
            {"id": "shore", "start_frame": 0, "end_frame": 8 * BAR, "loop": True},
            {
                "id": "beyond",
                "start_frame": 8 * BAR,
                "end_frame": 12 * BAR,
                "loop": beyond_loop,
            },
        ],
        "transitions": [
            {
                "from": "shore",
                "to": "beyond",
                "quantize": shore_to_beyond,
                "fade_frames": 24000,
                "stinger_event_id": "arrival",
            },
            {"from": "beyond", "to": "shore", "quantize": "bar", "fade_frames": 24000},
        ],
        "level_quantize": level_quantize,
        "fade_frames": 2400,
        "stems": {
            "score": {"bus": "music", "gain_db": 0, "min_level": 0},
            "pulse": {"bus": "music", "gain_db": -3, "min_level": 1},
            "crest": {"bus": "music", "gain_db": -6, "min_level": 2},
        },
    }


INITIAL = {"score_id": "causeway", "section": "shore", "level": 0}


def level_action(frame: int, level: int) -> Doc:
    return {"frame": frame, "op": "level", "level": level}


def section_action(frame: int, section: str) -> Doc:
    return {"frame": frame, "op": "section", "section": section}


def cancel_action(frame: int, target: str) -> Doc:
    return {"frame": frame, "op": "cancel", "target": target}


def decision(
    kind: str,
    request: int,
    due: int,
    value,
    status: str,
    resolved: int | None,
    fade: int,
    stinger: str | None = None,
) -> Doc:
    row: Doc = {
        "kind": kind,
        "request_frame": request,
        "due_frame": due,
        "value": value,
        "status": status,
        "fade_frames": fade,
    }
    if resolved is not None:
        row["resolved_frame"] = resolved
    if stinger is not None:
        row["stinger_event_id"] = stinger
    return row
