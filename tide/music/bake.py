"""Bake original 96 kHz mono masters and their Tide Gate rights records."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path
from typing import Any

import numpy as np
import scipy

from tide.common import PPQ, TideError, digest
from tide.music.instruments import render_note

Doc = dict[str, Any]
_RATE = 96_000

BAKES: dict[str, Doc] = {
    "tide_bell": {
        "kind": "synthesis",
        "seed": 153,
        "bpm": 96,
        "ticks": 2304,
        "instrument": {"patch": "bronze", "settings": {"decay_s": 1.35, "strike": 0.8}},
        "notes": [[0, 81, 1.0]],
        "partials_hz": [26230, 31720, 38280],
    },
    "shore_answer": {
        "kind": "score",
        "seed": 249,
        "bpm": 96,
        "ticks": 7680,
        "instrument": {"patch": "bronze", "settings": {"decay_s": 2.6, "strike": 0.42}},
        # Answer the rising fifth with a descending pair, leaving the last beat to ring.
        # Each row gives onset tick, MIDI pitch and velocity.
        "notes": [
            [0, 79, 0.81],
            [1440, 74, 0.67],
            [2160, 76, 0.48],
            [3360, 72, 0.64],
            [4320, 67, 0.78],
            [5280, 74, 0.52],
        ],
    },
}


def _render(name: str, spec: Doc) -> np.ndarray:
    frames_per_tick = _RATE * 60 / (PPQ * spec["bpm"])
    mono = np.zeros(round(spec["ticks"] * frames_per_tick))
    for index, (tick, midi, velocity) in enumerate(spec["notes"]):
        start = round(tick * frames_per_tick)
        note = render_note(
            spec["instrument"],
            midi=midi,
            velocity=velocity,
            duration_frames=round(PPQ * frames_per_tick),
            articulation="normal",
            seed=int(digest([spec["seed"], name, 0, index])[:8], 16),
            rate=_RATE,
        )
        dest = mono[start : start + len(note)]
        dest += note[: len(dest)].mean(axis=1)

    # Retain the very short high modes for slow sampler playback.
    if spec.get("partials_hz"):
        t = np.arange(len(mono)) / _RATE
        strike = 0.027 * np.minimum(t / 0.001, 1) * np.exp(-32 * t)
        for hz in spec["partials_hz"]:
            mono += strike * np.sin(2 * np.pi * hz * t)
    fade = _RATE // 50
    mono[-fade:] *= np.linspace(1, 0, fade)
    return mono


def _pcm24(mono: np.ndarray) -> bytes:
    # Pack the low three bytes of each little-endian signed sample.
    samples = np.rint(mono * (2**23 - 1)).clip(-(2**23), 2**23 - 1).astype("<i4")
    data = samples.view("u1").reshape(-1, 4)[:, :3].tobytes()
    fmt = struct.pack("<HHIIHH", 1, 1, _RATE, 3 * _RATE, 3, 24)
    return (
        b"RIFF"
        + struct.pack("<I", 36 + len(data))
        + b"WAVEfmt "
        + struct.pack("<I", len(fmt))
        + fmt
        + b"data"
        + struct.pack("<I", len(data))
        + data
    )


def _record(name: str, spec: Doc, source_id: str, frames: int) -> Doc:
    pitch = None
    if len(spec["notes"]) == 1:
        pitch = 440 * 2 ** ((spec["notes"][0][1] - 69) / 12)
    return {
        "version": 1,
        "source_id": source_id,
        "sample_rate": _RATE,
        "channels": 1,
        "frames": frames,
        "duration_s": frames / _RATE,
        "tags": sorted(
            {name.strip().lower(), "bronze", "bell" if pitch else "performance"}
        ),
        "pitch_hz": pitch,
        "parents": [],
        "provenance": {
            "kind": spec["kind"],
            "origin": f"tide/music/bake.py BAKES[{name}]",
            "input_hashes": [digest(spec)],
            "settings": spec,
            "seed": spec["seed"],
            "tools": {
                "tide.music": "0.1.0",
                "numpy": np.__version__,
                "scipy": scipy.__version__,
            },
            "rights": {
                "holder": "Tide Gate project",
                "license": "Original work, project-owned",
                "evidence": [
                    (
                        f"The Tide music workstream agent created {name} with "
                        "tide.music.bake from the committed bake spec for this project. "
                        "Authorized for game and standalone pack use."
                    )
                ],
                "game": "allow",
                "pack": "allow",
                "attribution": "",
            },
        },
    }


def bake_sources(sources_dir: Path) -> dict[str, str]:
    """Write content-addressed WAV and SourceRecord pairs and return their IDs."""
    ids = {}
    try:
        sources_dir.mkdir(parents=True, exist_ok=True)
        for name, spec in BAKES.items():
            mono = _render(name, spec)
            wav = _pcm24(mono)
            source_id = hashlib.sha256(wav).hexdigest()
            record = _record(name, spec, source_id, len(mono))
            sidecar = sources_dir / f"{source_id}.json"
            content = json.dumps(record, sort_keys=True, indent=2) + "\n"
            if sidecar.exists() and sidecar.read_bytes() != content.encode():
                raise TideError(
                    "INVALID_INPUT",
                    str(sidecar),
                    "Existing source metadata differs.",
                    "Review the rights record or bake into a fresh project.",
                )
            (sources_dir / f"{source_id}.wav").write_bytes(wav)
            sidecar.write_text(content, encoding="utf-8", newline="\n")
            ids[name] = source_id
    except OSError as error:
        raise TideError(
            "INVALID_INPUT", str(sources_dir), str(error), "Use a writable directory."
        ) from error
    return ids


def main(argv: list[str] | None = None) -> int:
    """Bake the native masters into a project's sources directory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(bake_sources(args.project / "sources"), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
