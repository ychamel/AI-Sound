"""Tiny authoring project and injectable, deterministic ports for Core tests."""

import json
from collections.abc import Callable
from pathlib import Path

import numpy as np

from tide.common import TideError
from tide.core.ports import Doc, Native, Ports


def make_project(tmp_path: Path, **overrides: Doc) -> Path:
    """Write into tmp_path. Overrides replace top-level fields by singular kind."""
    buses = {
        name: {"parent": "master", "gain_db": 0, "priority": 1}
        for name in ("music", "ambience", "foley", "signal", "ui")
    }
    buses["master"] = {"parent": None, "gain_db": 0, "priority": 1}
    surfaces = ["stone", "wet_wood"]
    docs: dict[str, Doc] = {
        "palette": {
            "id": "tiny",
            "mood": "quiet",
            "instruments": ["tone"],
            "motifs": [],
            "materials": [],
            "spaces": [],
            "priorities": [],
            "references": [],
            "avoid": [],
        },
        "mix": {
            "buses": buses,
            "max_voices": 8,
            "spatial": {"reference_m": 1, "max_m": 20},
            "profiles": {"A": [], "B": []},
        },
        "cue": {
            "id": "tone",
            "intent": "short tone",
            "frames": 4800,
            "seed": 1,
            "layers": [
                {
                    "type": "osc",
                    "wave": "sine",
                    "hz": 440,
                    "offset_frame": 0,
                    "frames": 4800,
                    "gain_db": -12,
                    "attack_frames": 48,
                    "release_frames": 48,
                }
            ],
        },
        "event": {
            "id": "footstep",
            "family": "foley",
            "behavior": "one_shot",
            "bus": "foley",
            "gain_db": 0,
            "priority": 1,
            "spatial": False,
            "polyphony": 4,
            "cooldown_frames": 0,
            "release_frames": 0,
            "selection": "no_repeat",
            "parameters": {
                "surface": {"type": "enum", "values": surfaces, "default": "stone"}
            },
            "takes": [
                {
                    "id": f"{s}_{i}",
                    "cue_id": "tone",
                    "when": {"surface": s},
                    "pitch_st": i,
                }
                for s in surfaces
                for i in range(2)
            ],
        },
        "scene": {
            "id": "replay",
            "frames": 9600,
            "seed": 7,
            "listener": [0, 0, 0],
            "emitters": {"player": [1, 0, 0]},
            "actions": [
                {
                    "frame": 0,
                    "op": "play",
                    "emitter": "player",
                    "layer": "steps",
                    "event_id": "footstep",
                }
            ],
            "markers": [],
            "expected": [],
        },
    }
    for kind, fields in docs.items():
        path = tmp_path / (
            f"{kind}.json"
            if kind in ("palette", "mix")
            else f"{kind}s/{fields['id']}.json"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        doc = dict(version=1, kind=kind, **fields) | overrides.get(kind, {})
        path.write_text(json.dumps(doc), encoding="utf-8")
    return tmp_path


class FakeSources:
    def __init__(self, records: dict[str, Doc] | None = None) -> None:
        self.records = records if records is not None else {}

    def record(self, source_id: str) -> Doc:
        if source_id not in self.records:
            raise TideError(
                "MISSING_SOURCE", source_id, "Unknown source", "Supply a fake record."
            )
        return self.records[source_id]

    def read_native(self, source_id: str) -> Native:
        rec = self.record(source_id)
        return rec.get("sample_rate", 48000), np.zeros(
            (rec["frames"], rec.get("channels", 1)), np.float32
        )


class FakeMusic:
    """One silent beat per score."""

    def validate_score(
        self,
        score: Doc,
        *,
        records: dict[str, Doc],
        buses: list[str],
        events: list[str],
    ) -> None:
        pass

    def compile_score(self, score: Doc) -> Doc:
        stems = {
            key: {k: stem[k] for k in ("bus", "gain_db", "min_level")}
            for key, stem in score["stems"].items()
        }
        section = {
            "id": score["sections"][0]["id"],
            "start_frame": 0,
            "end_frame": 24000,
            "loop": True,
        }
        return {
            "id": score["id"],
            "frames": 24000,
            "ppq": 960,
            "meter": [1, 4],
            "tempo": [{"tick": 0, "bpm": 120, "frame": 0}],
            "beats": [0, 24000],
            "bars": [0, 24000],
            "sections": [section],
            "transitions": [],
            "level_quantize": "now",
            "fade_frames": 0,
            "stems": stems,
        }

    def render_stem(
        self, score: Doc, stem_id: str, read_source: Callable[[str], Native]
    ) -> np.ndarray:
        return np.zeros((24000, 2), np.float32)

    def schedule(
        self, music: Doc, initial: Doc, actions: list[Doc], frames: int
    ) -> list[Doc]:
        return []


def fake_ports() -> Ports:
    return Ports(FakeSources(), FakeMusic())


def add_score(root: Path) -> None:
    score = {
        "kind": "score",
        "version": 1,
        "id": "song",
        "seed": 1,
        "ppq": 960,
        "meter": [1, 4],
        "tempo": [{"tick": 0, "bpm": 120}],
        "length_ticks": 960,
        "harmony": [{"tick": 0, "root_midi": 60, "intervals": [0]}],
        "instruments": {"piano": {"patch": "keys", "source_id": "a" * 64}},
        "motifs": {},
        "stems": {
            "keys": {
                "bus": "music",
                "min_level": 0,
                "gain_db": 0,
                "parts": [],
                "performances": [
                    {
                        "source_id": "b" * 64,
                        "start_native": 0,
                        "end_native": 10,
                        "tick": 0,
                        "gain_db": 0,
                    }
                ],
            }
        },
        "sections": [{"id": "intro", "start_tick": 0, "end_tick": 960, "loop": True}],
        "transitions": [
            {
                "from": "intro",
                "to": "intro",
                "quantize": "now",
                "fade_frames": 0,
                "stinger_event_id": "footstep",
            }
        ],
        "level_quantize": "now",
        "fade_frames": 0,
    }
    (root / "scores").mkdir()
    (root / "scores/song.json").write_text(json.dumps(score))
