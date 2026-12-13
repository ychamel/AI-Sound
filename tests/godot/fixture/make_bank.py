"""Build the small deterministic bank used by the Godot development checks."""

from __future__ import annotations

import argparse
import array
import hashlib
import io
import json
import math
import sys
import wave
from pathlib import Path
from typing import Any

SAMPLE_RATE = 48_000
SCENE_FRAMES = 960_000
FRAMES_PER_BEAT = 30_000
FRAMES_PER_BAR = 120_000
SCORE_BARS = 12
SCORE_FRAMES = FRAMES_PER_BAR * SCORE_BARS
SEED = 17


def _wave_bytes(frames: int, frequency_hz: float) -> bytes:
    samples = array.array("h")
    amplitude = 5_898
    for frame in range(frames):
        value = round(
            amplitude * math.sin(2.0 * math.pi * frequency_hz * frame / SAMPLE_RATE)
        )
        samples.extend((value, value))
    if sys.byteorder != "little":
        samples.byteswap()

    output = io.BytesIO()
    with wave.open(output, "wb") as wav_file:
        wav_file.setnchannels(2)
        wav_file.setsampwidth(2)
        wav_file.setframerate(SAMPLE_RATE)
        wav_file.writeframes(samples.tobytes())
    return output.getvalue()


class _AssetWriter:
    def __init__(self, audio_dir: Path) -> None:
        self.audio_dir = audio_dir
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        self.assets: dict[str, dict[str, Any]] = {}

    def tone(self, frames: int, frequency_hz: float) -> str:
        wav_bytes = _wave_bytes(frames, frequency_hz)
        asset_id = hashlib.sha256(wav_bytes).hexdigest()
        if asset_id not in self.assets:
            (self.audio_dir / f"{asset_id}.wav").write_bytes(wav_bytes)
            self.assets[asset_id] = {
                "path": f"audio/{asset_id}.wav",
                "sha256": asset_id,
                "frames": frames,
                "sample_rate": SAMPLE_RATE,
                "channels": 2,
                "codec": "pcm_s16le",
                "source_ids": [],
                "lineage": [],
            }
        return asset_id


def _add_cue(
    cues: dict[str, dict[str, Any]],
    assets: _AssetWriter,
    cue_id: str,
    frames: int,
    frequency_hz: float,
    intent: str,
    loop: list[int] | None = None,
) -> None:
    cue: dict[str, Any] = {
        "id": cue_id,
        "asset_id": assets.tone(frames, frequency_hz),
        "intent": intent,
    }
    if loop is not None:
        cue["loop"] = loop
    cues[cue_id] = cue


def _event(
    event_id: str,
    family: str,
    behavior: str,
    bus: str,
    takes: list[dict[str, Any]],
    *,
    spatial: bool = False,
    priority: int = 80,
    cooldown_frames: int = 0,
    release_frames: int = 0,
    parameters: dict[str, dict[str, Any]] | None = None,
    modulation: list[dict[str, Any]] | None = None,
    start_cue_id: str | None = None,
    release_cue_id: str | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "version": 1,
        "kind": "event",
        "id": event_id,
        "family": family,
        "behavior": behavior,
        "bus": bus,
        "gain_db": 0.0,
        "priority": priority,
        "spatial": spatial,
        "polyphony": 4,
        "cooldown_frames": cooldown_frames,
        "release_frames": release_frames,
        "selection": "no_repeat" if event_id == "footstep" else "first",
        "parameters": parameters or {},
        "takes": takes,
    }
    if modulation:
        result["modulation"] = modulation
    if start_cue_id is not None:
        result["start_cue_id"] = start_cue_id
    if release_cue_id is not None:
        result["release_cue_id"] = release_cue_id
    return result


def _footstep_takes() -> list[dict[str, Any]]:
    return [
        {
            "id": "stone_a",
            "cue_id": "footstep_stone_a",
            "when": {"surface": "stone"},
            "gain_db": 0.0,
        },
        {
            "id": "stone_b",
            "cue_id": "footstep_stone_b",
            "when": {"surface": "stone"},
            "gain_db": -1.0,
        },
        {
            "id": "wet_wood_a",
            "cue_id": "footstep_wet_wood_a",
            "when": {"surface": "wet_wood"},
            "gain_db": 0.0,
        },
        {
            "id": "wet_wood_b",
            "cue_id": "footstep_wet_wood_b",
            "when": {"surface": "wet_wood"},
            "gain_db": -1.0,
        },
    ]


def _make_events() -> dict[str, dict[str, Any]]:
    return {
        "ui_accept": _event(
            "ui_accept",
            "ui",
            "one_shot",
            "ui",
            [{"id": "accept", "cue_id": "ui_accept"}],
            priority=120,
        ),
        "ui_denied": _event(
            "ui_denied",
            "ui",
            "one_shot",
            "ui",
            [{"id": "denied", "cue_id": "ui_denied"}],
            priority=120,
        ),
        "footstep": _event(
            "footstep",
            "foley",
            "one_shot",
            "foley",
            _footstep_takes(),
            spatial=True,
            cooldown_frames=12_000,
            parameters={
                "surface": {
                    "type": "enum",
                    "values": ["stone", "wet_wood"],
                    "default": "stone",
                },
                "speed": {"type": "number", "min": 0.0, "max": 1.0, "default": 0.5},
                "weight": {"type": "number", "min": 0.0, "max": 1.0, "default": 0.5},
            },
            modulation=[
                {"parameter": "speed", "target": "pitch_st", "range": [-2.0, 2.0]},
                {"parameter": "weight", "target": "gain_db", "range": [-4.0, 0.0]},
            ],
        ),
        "coast": _event(
            "coast",
            "weather",
            "bed",
            "ambience",
            [{"id": "bed", "cue_id": "coast_bed"}],
            priority=45,
            release_frames=12_000,
        ),
        "gate_unlock": _event(
            "gate_unlock",
            "machine",
            "one_shot",
            "signal",
            [{"id": "unlock", "cue_id": "gate_unlock"}],
            priority=100,
        ),
        "gate_motion": _event(
            "gate_motion",
            "machine",
            "sustain",
            "signal",
            [{"id": "body", "cue_id": "gate_motion_loop"}],
            priority=85,
            release_frames=24_000,
            parameters={
                "speed": {"type": "number", "min": 0.0, "max": 1.0, "default": 0.5}
            },
            modulation=[
                {"parameter": "speed", "target": "pitch_st", "range": [-3.0, 3.0]}
            ],
            start_cue_id="gate_motion_start",
            release_cue_id="gate_motion_release",
        ),
        "inside": _event(
            "inside",
            "weather",
            "bed",
            "ambience",
            [{"id": "bed", "cue_id": "inside_bed"}],
            priority=40,
            release_frames=12_000,
        ),
        "gull": _event(
            "gull",
            "creature",
            "one_shot",
            "ambience",
            [{"id": "call", "cue_id": "gull_call"}],
            spatial=True,
            priority=55,
        ),
        "arrival": _event(
            "arrival",
            "stinger",
            "one_shot",
            "signal",
            [{"id": "hit", "cue_id": "arrival_hit"}],
            priority=110,
        ),
    }


def _make_score(assets: _AssetWriter) -> dict[str, Any]:
    stem_specs = (("score", 0, 110.0), ("pulse", 1, 220.0), ("crest", 2, 330.0))
    stems: dict[str, dict[str, Any]] = {}
    for stem_id, min_level, frequency_hz in stem_specs:
        stems[stem_id] = {
            "asset_id": assets.tone(SCORE_FRAMES, frequency_hz),
            "bus": "music",
            "gain_db": -6.0 if stem_id == "score" else -9.0,
            "min_level": min_level,
        }

    return {
        "id": "causeway",
        "frames": SCORE_FRAMES,
        "ppq": 960,
        "meter": [4, 4],
        "tempo": [{"tick": 0, "bpm": 96, "frame": 0}],
        "beats": list(range(0, SCORE_FRAMES + 1, FRAMES_PER_BEAT)),
        "bars": list(range(0, SCORE_FRAMES + 1, FRAMES_PER_BAR)),
        "sections": [
            {
                "id": "shore",
                "start_frame": 0,
                "end_frame": FRAMES_PER_BAR * 8,
                "loop": True,
            },
            {
                "id": "beyond",
                "start_frame": FRAMES_PER_BAR * 8,
                "end_frame": SCORE_FRAMES,
                "loop": False,
            },
        ],
        "transitions": [
            {
                "from": "shore",
                "to": "beyond",
                "quantize": "bar",
                "fade_frames": 24_000,
                "stinger_event_id": "arrival",
            },
            {"from": "beyond", "to": "shore", "quantize": "bar", "fade_frames": 24_000},
        ],
        "level_quantize": "bar",
        "fade_frames": 12_000,
        "stems": stems,
    }


def _make_mix() -> dict[str, Any]:
    return {
        "version": 1,
        "kind": "mix",
        "buses": {
            "master": {"parent": None, "gain_db": 0.0, "priority": 255},
            "music": {"parent": "master", "gain_db": 0.0, "priority": 50},
            "ambience": {"parent": "master", "gain_db": 0.0, "priority": 40},
            "foley": {"parent": "master", "gain_db": 0.0, "priority": 60},
            "signal": {"parent": "master", "gain_db": 0.0, "priority": 100},
            "ui": {"parent": "master", "gain_db": 0.0, "priority": 200},
        },
        "max_voices": 16,
        "spatial": {"reference_m": 2.0, "max_m": 24.0},
        "profiles": {
            "A": [],
            "B": [
                {
                    "trigger": "gate_unlock",
                    "bus": "music",
                    "depth_db": -5.0,
                    "attack_frames": 1_680,
                    "hold_frames": 18_960,
                    "release_frames": 34_080,
                }
            ],
        },
    }


def _select_play(
    event: dict[str, Any],
    params: dict[str, Any],
    emitter: str,
    seed: int,
    count: int,
    prior_take_id: str | None,
) -> dict[str, Any] | None:
    eligible = [
        take
        for take in event["takes"]
        if all(
            params.get(name, event["parameters"].get(name, {}).get("default")) == value
            for name, value in take.get("when", {}).items()
        )
    ]
    if not eligible:
        return None
    if event["selection"] == "first":
        return eligible[0]
    if event["selection"] == "no_repeat" and len(eligible) > 1:
        eligible = [take for take in eligible if take["id"] != prior_take_id]
    take_index = int(
        hashlib.sha256(f"{seed}|{event['id']}|{emitter}|{count}".encode()).hexdigest()[
            :7
        ],
        16,
    ) % len(eligible)
    return eligible[take_index]


def _play_rows(
    actions: list[dict[str, Any]],
    events: dict[str, dict[str, Any]],
    cues: dict[str, dict[str, Any]],
    emitters: dict[str, list[float]],
    seed: int,
) -> list[dict[str, Any]]:
    counts: dict[tuple[str, str], int] = {}
    previous: dict[tuple[str, str], str] = {}
    last_accepted: dict[tuple[str, str], int] = {}
    rows: list[dict[str, Any]] = []
    for action in actions:
        if action["op"] != "play":
            continue
        event_id = action["event_id"]
        event = events[event_id]
        emitter = action["emitter"]
        key = (event_id, emitter)
        frame = action["frame"]
        params = action.get("params", {})
        row: dict[str, Any] = {
            "frame": frame,
            "event_id": event_id,
            "emitter": emitter,
            "layer": action["layer"],
            "params": params,
        }
        if (
            key in last_accepted
            and frame - last_accepted[key] < event["cooldown_frames"]
        ):
            row.update({"status": "dropped", "reason": "cooldown"})
            rows.append(row)
            continue

        count = counts.get(key, 0)
        take = _select_play(event, params, emitter, seed, count, previous.get(key))
        if take is None:
            row.update({"status": "dropped", "reason": "no_eligible_take"})
            rows.append(row)
            continue

        cue = cues[take["cue_id"]]
        gain_db = event["gain_db"] + take.get("gain_db", 0.0)
        pitch_st = take.get("pitch_st", 0.0)
        for modulation in event.get("modulation", []):
            parameter = event["parameters"][modulation["parameter"]]
            value = params.get(modulation["parameter"], parameter["default"])
            fraction = (value - parameter["min"]) / (
                parameter["max"] - parameter["min"]
            )
            low, high = modulation["range"]
            offset = low + fraction * (high - low)
            if modulation["target"] == "gain_db":
                gain_db += offset
            else:
                pitch_st += offset
        row.update(
            {
                "status": "played",
                "take_id": take["id"],
                "cue_id": take["cue_id"],
                "asset_id": cue["asset_id"],
                "gain_db": gain_db,
                "pitch_st": pitch_st,
            }
        )
        if event["spatial"]:
            row["position"] = emitters[emitter]
        rows.append(row)
        counts[key] = count + 1
        previous[key] = take["id"]
        last_accepted[key] = frame
    return rows


def _decision(
    kind: str,
    request_frame: int,
    due_frame: int,
    value: int,
    status: str,
    resolved_frame: int,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "request_frame": request_frame,
        "due_frame": due_frame,
        "value": value,
        "status": status,
        "resolved_frame": resolved_frame,
        "fade_frames": 12_000,
    }


def _make_trace(
    scene_id: str,
    actions: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
    plays: list[dict[str, Any]],
    emitters: dict[str, list[float]],
    markers: list[dict[str, Any]],
) -> dict[str, Any]:
    expected = [{"frame": 0, "description": "Coast and the first footstep begin."}]
    if scene_id == "replay":
        expected.append(
            {
                "frame": 360_000,
                "description": "The level one stem starts on the bar boundary.",
            }
        )
    else:
        expected.append(
            {
                "frame": 345_000,
                "description": "The pending level change is cancelled before its boundary.",
            }
        )
    expected.append(
        {
            "frame": 480_000,
            "description": "Gate unlock triggers the profile B music duck.",
        }
    )
    if scene_id == "replay":
        expected.append(
            {
                "frame": 720_000,
                "description": "The level zero request applies on the bar boundary.",
            }
        )

    return {
        "version": 1,
        "scene_id": scene_id,
        "sample_rate": SAMPLE_RATE,
        "frames": SCENE_FRAMES,
        "seed": SEED,
        "listener": [0.0, 0.0, 0.0],
        "emitters": emitters,
        "music": {"score_id": "causeway", "section": "shore", "level": 0},
        "actions": actions,
        "decisions": decisions,
        "plays": plays,
        "markers": markers,
        "expected": expected,
    }


def _write_json(path: Path, value: dict[str, Any]) -> bytes:
    encoded = (
        json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    ).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encoded)
    return encoded


def generate(out_dir: Path) -> Path:
    bank_dir = out_dir / "bank"
    bank_dir.mkdir(parents=True, exist_ok=True)
    assets = _AssetWriter(bank_dir / "audio")
    cues: dict[str, dict[str, Any]] = {}
    cue_specs = [
        ("ui_accept", 4_800, 880.0, "A short bright interface confirmation.", None),
        ("ui_denied", 4_800, 330.0, "A short low interface denial.", None),
        ("footstep_stone_a", 3_600, 190.0, "A synthetic stone footstep, take A.", None),
        ("footstep_stone_b", 3_600, 245.0, "A synthetic stone footstep, take B.", None),
        (
            "footstep_wet_wood_a",
            3_600,
            285.0,
            "A synthetic wet wood footstep, take A.",
            None,
        ),
        (
            "footstep_wet_wood_b",
            3_600,
            345.0,
            "A synthetic wet wood footstep, take B.",
            None,
        ),
        (
            "coast_bed",
            9_600,
            74.0,
            "A small looping coastal ambience tone.",
            [0, 9_600],
        ),
        ("gate_unlock", 7_200, 520.0, "A synthetic gate unlock signal.", None),
        (
            "gate_motion_start",
            4_800,
            130.0,
            "The start of the gate mechanism sustain.",
            None,
        ),
        (
            "gate_motion_loop",
            9_600,
            155.0,
            "The looping body of the gate mechanism sustain.",
            [0, 9_600],
        ),
        (
            "gate_motion_release",
            4_800,
            95.0,
            "The release of the gate mechanism sustain.",
            None,
        ),
        (
            "inside_bed",
            9_600,
            62.0,
            "A small looping interior ambience tone.",
            [0, 9_600],
        ),
        ("gull_call", 7_200, 760.0, "A synthetic spatial gull call.", None),
        ("arrival_hit", 9_600, 440.0, "A synthetic arrival stinger.", None),
    ]
    for cue_id, frames, frequency_hz, intent, loop in cue_specs:
        _add_cue(cues, assets, cue_id, frames, frequency_hz, intent, loop)

    events = _make_events()
    score = _make_score(assets)
    emitters = {
        "player": [0.0, 0.0, -1.0],
        "world": [0.0, 0.0, -3.0],
        "gate": [2.0, 0.0, -2.0],
        "gull": [-5.0, 3.0, -8.0],
    }
    actions: list[dict[str, Any]] = [
        {
            "frame": 0,
            "op": "play",
            "event_id": "coast",
            "emitter": "world",
            "layer": "ambience",
        },
        {
            "frame": 0,
            "op": "play",
            "event_id": "footstep",
            "emitter": "player",
            "layer": "steps",
            "params": {"surface": "stone", "speed": 0.5, "weight": 0.5},
            "position": emitters["player"],
        },
        {
            "frame": 30_000,
            "op": "play",
            "event_id": "footstep",
            "emitter": "player",
            "layer": "steps",
            "params": {"surface": "wet_wood", "speed": 0.7, "weight": 0.4},
            "position": emitters["player"],
        },
        {
            "frame": 60_000,
            "op": "play",
            "event_id": "footstep",
            "emitter": "player",
            "layer": "steps",
            "params": {"surface": "stone", "speed": 0.6, "weight": 0.7},
            "position": emitters["player"],
        },
        {
            "frame": 66_000,
            "op": "play",
            "event_id": "footstep",
            "emitter": "player",
            "layer": "steps",
            "params": {"surface": "wet_wood", "speed": 0.8, "weight": 0.5},
            "position": emitters["player"],
        },
        {
            "frame": 90_000,
            "op": "play",
            "event_id": "footstep",
            "emitter": "player",
            "layer": "steps",
            "params": {"surface": "wet_wood", "speed": 0.9, "weight": 0.3},
            "position": emitters["player"],
        },
        {"frame": 330_240, "op": "level", "level": 1},
        {
            "frame": 480_000,
            "op": "play",
            "event_id": "gate_unlock",
            "emitter": "gate",
            "layer": "gate",
        },
        {"frame": 700_800, "op": "level", "level": 0},
    ]
    plays = _play_rows(actions, events, cues, emitters, SEED)
    markers = [
        {"frame": 0, "label": "coast and first step"},
        {"frame": 360_000, "label": "level one applied"},
        {"frame": 480_000, "label": "gate unlock"},
        {"frame": 534_720, "label": "music duck released"},
        {"frame": 720_000, "label": "level zero applied"},
    ]

    replay_decisions = [
        _decision("level", 330_240, 360_000, 1, "applied", 360_000),
        _decision("level", 700_800, 720_000, 0, "applied", 720_000),
    ]
    replay_trace = _make_trace(
        "replay", actions, replay_decisions, plays, emitters, markers
    )
    replay_trace_bytes = _write_json(bank_dir / "traces" / "replay.json", replay_trace)

    retreat_actions: list[dict[str, Any]] = [
        action
        for action in actions
        if action.get("op") != "level" or action["level"] != 0
    ]
    retreat_actions.append({"frame": 345_000, "op": "cancel", "target": "level"})
    retreat_actions.sort(key=lambda action: action["frame"])
    retreat_decisions = [_decision("level", 330_240, 360_000, 1, "cancelled", 345_000)]
    retreat_markers: list[dict[str, Any]] = [
        markers[0],
        {"frame": 345_000, "label": "retreat cancels pending level"},
        markers[2],
        markers[3],
    ]
    retreat_markers.sort(key=lambda marker: marker["frame"])
    retreat_trace = _make_trace(
        "replay_retreat",
        retreat_actions,
        retreat_decisions,
        plays,
        emitters,
        retreat_markers,
    )
    retreat_trace_bytes = _write_json(
        bank_dir / "traces" / "replay_retreat.json", retreat_trace
    )

    bank = {
        "version": 1,
        "project_id": "tide_gate_fixture",
        "target": "scene:replay",
        "use": "game",
        "sample_rate": SAMPLE_RATE,
        "channels": 2,
        "codec": "pcm_s16le",
        "assets": assets.assets,
        "sources": {},
        "cues": cues,
        "events": events,
        "scores": {"causeway": score},
        "mix": _make_mix(),
        "scenes": {
            "replay": {
                "id": "replay",
                "frames": SCENE_FRAMES,
                "seed": SEED,
                "listener": [0.0, 0.0, 0.0],
                "emitters": emitters,
                "music": {"score_id": "causeway", "section": "shore", "level": 0},
                "markers": markers,
                "trace": "traces/replay.json",
                "trace_sha256": hashlib.sha256(replay_trace_bytes).hexdigest(),
            },
            "replay_retreat": {
                "id": "replay_retreat",
                "frames": SCENE_FRAMES,
                "seed": SEED,
                "listener": [0.0, 0.0, 0.0],
                "emitters": emitters,
                "music": {"score_id": "causeway", "section": "shore", "level": 0},
                "markers": retreat_markers,
                "trace": "traces/replay_retreat.json",
                "trace_sha256": hashlib.sha256(retreat_trace_bytes).hexdigest(),
            },
        },
    }
    _write_json(bank_dir / "bank.json", bank)
    return bank_dir / "bank.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out", required=True, type=Path, help="output directory containing bank/"
    )
    args = parser.parse_args(argv)
    bank_path = generate(args.out)
    print(bank_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
