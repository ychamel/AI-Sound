"""Hand-made bank fixtures for release tests: tiny real WAVs plus bank.json/trace files.

Independent of the compiler: banks are assembled from the v1 bank contract so rights,
projection and export behaviour can be tested with exact, predictable bytes.
"""

from __future__ import annotations

import hashlib
import json
import math
import struct
import wave
from pathlib import Path
from typing import Any

Doc = dict[str, Any]
FRAMES = 4800


def rights(game: str = "allow", pack: str = "allow", holder: str = "Tide Gate team",
           license: str = "Original work, creator authorized", evidence: list[str] | None = None,
           attribution: str = "") -> Doc:
    return {"holder": holder, "license": license,
            "evidence": ["statement: made for this project"] if evidence is None else evidence,
            "game": game, "pack": pack, "attribution": attribution}


def contribution(kind: str = "synthesis", input_hashes: list[str] | None = None,
                 rights_: Doc | None = None, **extra: Any) -> Doc:
    doc = {"kind": kind, "origin": "fixture", "input_hashes": input_hashes or [], "settings": {},
           "tools": {"fixture": "1"}, "rights": rights_ or rights()}
    doc.update(extra)
    return doc


def write_pcm_wav(path: Path, seed: int, frames: int = FRAMES, samples: list[int] | None = None) -> str:
    """Write 48 kHz stereo PCM16; distinct `seed` gives distinct bytes. Return sha256."""
    path.parent.mkdir(parents=True, exist_ok=True)
    freq = 220.0 + 37.0 * seed
    left = samples or [int(6000 * math.sin(2 * math.pi * freq * i / 48000)) for i in range(frames)]
    data = b"".join(struct.pack("<hh", s, s) for s in left)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(data)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _event(event_id: str, takes: list[str], bus: str, start: str | None, release: str | None) -> Doc:
    doc: Doc = {"version": 1, "kind": "event", "id": event_id, "family": "foley",
                "behavior": "sustain" if start or release else "one_shot", "bus": bus, "gain_db": 0,
                "priority": 10, "spatial": False, "polyphony": 4, "cooldown_frames": 0,
                "release_frames": 0, "selection": "first", "parameters": {},
                "takes": [{"id": f"t{i}", "cue_id": cue} for i, cue in enumerate(takes)]}
    if start:
        doc["start_cue_id"] = start
    if release:
        doc["release_cue_id"] = release
    return doc


class BankBuilder:
    """Assemble a review bank. Each add_* returns the id used to refer to the object."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.bank: Doc = {"version": 1, "project_id": "fixture", "target": "scene:replay", "use": "review",
                          "sample_rate": 48000, "channels": 2, "codec": "pcm_s16le", "assets": {},
                          "sources": {}, "cues": {}, "events": {}, "scores": {}, "scenes": {},
                          "mix": {"version": 1, "kind": "mix", "max_voices": 16,
                                  "spatial": {"reference_m": 1, "max_m": 30},
                                  "buses": {"master": {"parent": None}, "foley": {"parent": "master"},
                                            "music": {"parent": "master"}},
                                  "profiles": {"A": [], "B": []}}}
        self._n = 0

    def source(self, name: str, rights_: Doc | None = None, parents: list[str] | None = None,
               kind: str = "recording", **extra: Any) -> str:
        sid = hashlib.sha256(f"native:{name}".encode()).hexdigest()
        self.bank["sources"][sid] = {
            "version": 1, "source_id": sid, "sample_rate": 96000, "channels": 1, "frames": 96000,
            "duration_s": 1.0, "tags": [name], "pitch_hz": None, "parents": parents or [],
            "provenance": contribution(kind, rights_=rights_, **extra)}
        return sid

    def asset(self, name: str, sources: list[str] | None = None, rights_: Doc | None = None,
              inputs: list[str] | None = None, lineage: list[Doc] | None = None,
              samples: list[int] | None = None) -> str:
        self._n += 1
        sha = write_pcm_wav(self.root / "_tmp.wav", self._n, samples=samples)
        path = self.root / "audio" / f"{sha}.wav"
        path.parent.mkdir(parents=True, exist_ok=True)
        (self.root / "_tmp.wav").replace(path)
        self.bank["assets"][sha] = {
            "path": f"audio/{sha}.wav", "sha256": sha, "frames": len(samples) if samples else FRAMES,
            "sample_rate": 48000, "channels": 2, "codec": "pcm_s16le", "source_ids": sources or [],
            "lineage": [contribution(input_hashes=(sources or []) + (inputs or []), rights_=rights_)]
            if lineage is None else lineage}
        return sha

    def cue(self, cue_id: str, asset_id: str, loop: list[int] | None = None) -> str:
        cue: Doc = {"id": cue_id, "asset_id": asset_id, "intent": cue_id}
        if loop:
            cue["loop"] = loop
        self.bank["cues"][cue_id] = cue
        return cue_id

    def event(self, event_id: str, takes: list[str], bus: str = "foley", start: str | None = None,
              release: str | None = None) -> str:
        self.bank["events"][event_id] = _event(event_id, takes, bus, start, release)
        return event_id

    def score(self, score_id: str, stems: dict[str, str], stinger: str | None = None) -> str:
        self.bank["scores"][score_id] = {
            "id": score_id, "frames": FRAMES, "ppq": 960, "meter": [4, 4],
            "tempo": [{"tick": 0, "bpm": 96, "frame": 0}], "beats": [0, FRAMES], "bars": [0, FRAMES],
            "sections": [{"id": "shore", "start_frame": 0, "end_frame": FRAMES, "loop": True}],
            "transitions": [{"from": "shore", "to": "shore", "quantize": "bar", "fade_frames": 0,
                             **({"stinger_event_id": stinger} if stinger else {})}],
            "level_quantize": "bar", "fade_frames": 0,
            "stems": {s: {"asset_id": a, "bus": "music", "gain_db": 0, "min_level": i}
                      for i, (s, a) in enumerate(stems.items())}}
        return score_id

    def duck(self, profile: str, trigger: str) -> None:
        self.bank["mix"]["profiles"][profile].append(
            {"trigger": trigger, "bus": "music", "depth_db": -5, "attack_frames": 1680,
             "hold_frames": 18960, "release_frames": 34080})

    def scene(self, scene_id: str, plays: list[tuple[str, str]], score: str | None = None) -> str:
        """`plays` are (event_id, asset_id) rows placed 100 frames apart."""
        trace: Doc = {"version": 1, "scene_id": scene_id, "sample_rate": 48000, "frames": FRAMES, "seed": 1,
                      "listener": [0, 0, 0], "emitters": {"player": [0, 0, 0]}, "actions": [],
                      "decisions": [], "markers": [], "expected": [],
                      "plays": [{"frame": 100 * i, "event_id": e, "emitter": "player", "layer": "steps",
                                 "params": {}, "status": "played", "take_id": "t0", "asset_id": a}
                                for i, (e, a) in enumerate(plays)]}
        if score:
            trace["music"] = {"score_id": score, "section": "shore", "level": 0}
        trace_path = self.root / "traces" / f"{scene_id}.json"
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        trace_path.write_text(json.dumps(trace, sort_keys=True), encoding="utf-8")
        scene: Doc = {"id": scene_id, "frames": FRAMES, "seed": 1, "listener": [0, 0, 0],
                      "emitters": {"player": [0, 0, 0]}, "markers": [],
                      "trace": f"traces/{scene_id}.json",
                      "trace_sha256": hashlib.sha256(trace_path.read_bytes()).hexdigest()}
        if score:
            scene["music"] = trace["music"]
        self.bank["scenes"][scene_id] = scene
        return scene_id

    def write(self) -> Path:
        (self.root / "bank.json").write_text(json.dumps(self.bank, sort_keys=True, indent=1), encoding="utf-8")
        return self.root / "bank.json"


def tree_files(root: Path) -> set[str]:
    """Relative POSIX paths of every file below root."""
    return {p.relative_to(root).as_posix() for p in Path(root).rglob("*") if p.is_file()}
