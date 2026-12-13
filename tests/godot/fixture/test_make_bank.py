"""Contract tests for the deterministic Godot fixture bank generator."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from typing import Any

FIXTURE_DIR = Path(__file__).parent
GENERATOR = FIXTURE_DIR / "make_bank.py"
SAMPLE_RATE = 48_000
SCENE_FRAMES = 960_000
SCORE_FRAMES = 1_440_000


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _tree_bytes(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _expected_take(
    event: dict[str, Any],
    params: dict[str, Any],
    seed: int,
    emitter: str,
    count: int,
    previous_take_id: str | None,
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
    if len(eligible) > 1:
        eligible = [take for take in eligible if take["id"] != previous_take_id]
    selector = f"{seed}|{event['id']}|{emitter}|{count}".encode()
    index = int(hashlib.sha256(selector).hexdigest()[:7], 16) % len(eligible)
    return eligible[index]


class MakeBankTest(unittest.TestCase):
    _temporary: tempfile.TemporaryDirectory[str]
    temp_dir: Path
    output_dir: Path
    bank_dir: Path
    bank: dict[str, Any]

    @classmethod
    def setUpClass(cls) -> None:
        cls._temporary = tempfile.TemporaryDirectory()
        cls.temp_dir = Path(cls._temporary.name)
        cls.output_dir = cls.temp_dir / "generated"
        subprocess.run(
            [sys.executable, str(GENERATOR), "--out", str(cls.output_dir)],
            check=True,
            capture_output=True,
            text=True,
        )
        cls.bank_dir = cls.output_dir / "bank"
        cls.bank = _read_json(cls.bank_dir / "bank.json")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._temporary.cleanup()

    def test_bank_assets_are_hashed_pcm16_and_resolve(self) -> None:
        self.assertEqual(self.bank["version"], 1)
        self.assertEqual(self.bank["target"], "scene:replay")
        self.assertEqual(self.bank["use"], "game")
        self.assertEqual(self.bank["sources"], {})
        self.assertEqual(self.bank["sample_rate"], SAMPLE_RATE)
        self.assertEqual(self.bank["channels"], 2)
        self.assertEqual(self.bank["codec"], "pcm_s16le")

        for asset_id, asset in self.bank["assets"].items():
            wav_path = self.bank_dir / asset["path"]
            wav_bytes = wav_path.read_bytes()
            self.assertEqual(asset["sha256"], asset_id)
            self.assertEqual(hashlib.sha256(wav_bytes).hexdigest(), asset_id)
            self.assertEqual(Path(asset["path"]).name, f"{asset_id}.wav")
            with wave.open(str(wav_path), "rb") as wav_file:
                self.assertEqual(wav_file.getnchannels(), 2)
                self.assertEqual(wav_file.getframerate(), SAMPLE_RATE)
                self.assertEqual(wav_file.getsampwidth(), 2)
                self.assertEqual(wav_file.getnframes(), asset["frames"])
                self.assertEqual(
                    len(wav_file.readframes(asset["frames"])), asset["frames"] * 4
                )

        for cue_id, cue in self.bank["cues"].items():
            self.assertEqual(cue["id"], cue_id)
            self.assertIn(cue["asset_id"], self.bank["assets"])
            if "loop" in cue:
                self.assertGreaterEqual(cue["loop"][0], 0)
                self.assertEqual(
                    cue["loop"][1], self.bank["assets"][cue["asset_id"]]["frames"]
                )

        for event_id, event in self.bank["events"].items():
            self.assertEqual(event["id"], event_id)
            cue_ids = [take["cue_id"] for take in event["takes"]]
            cue_ids.extend(
                event[key] for key in ("start_cue_id", "release_cue_id") if key in event
            )
            self.assertTrue(cue_ids)
            for cue_id in cue_ids:
                self.assertIn(cue_id, self.bank["cues"])

        score = self.bank["scores"]["causeway"]
        self.assertEqual(score["frames"], SCORE_FRAMES)
        self.assertEqual(score["beats"][0], 0)
        self.assertEqual(score["beats"][-1], score["frames"])
        self.assertEqual(score["bars"][0], 0)
        self.assertEqual(score["bars"][-1], score["frames"])
        self.assertEqual(score["sections"][0]["end_frame"], 960_000)
        self.assertEqual(score["sections"][1]["end_frame"], score["frames"])
        for stem in score["stems"].values():
            self.assertIn(stem["asset_id"], self.bank["assets"])
            self.assertEqual(
                self.bank["assets"][stem["asset_id"]]["frames"], score["frames"]
            )

    def test_events_mix_and_score_match_fixture_contract(self) -> None:
        self.assertEqual(
            set(self.bank["events"]),
            {
                "ui_accept",
                "ui_denied",
                "footstep",
                "coast",
                "gate_unlock",
                "gate_motion",
                "inside",
                "gull",
                "arrival",
            },
        )
        footstep = self.bank["events"]["footstep"]
        surface_takes = {
            surface: [
                take for take in footstep["takes"] if take["when"]["surface"] == surface
            ]
            for surface in ("stone", "wet_wood")
        }
        self.assertEqual(
            {surface: len(takes) for surface, takes in surface_takes.items()},
            {"stone": 2, "wet_wood": 2},
        )
        take_assets = {
            self.bank["cues"][take["cue_id"]]["asset_id"]
            for takes in surface_takes.values()
            for take in takes
        }
        self.assertEqual(len(take_assets), 4)

        for event_id in ("coast", "inside"):
            event = self.bank["events"][event_id]
            self.assertEqual(event["behavior"], "bed")
            cue_id = event["takes"][0]["cue_id"]
            self.assertEqual(self.bank["cues"][cue_id]["loop"][0], 0)
        gate_motion = self.bank["events"]["gate_motion"]
        self.assertEqual(gate_motion["behavior"], "sustain")
        self.assertIn("speed", gate_motion["parameters"])
        self.assertIn(gate_motion["start_cue_id"], self.bank["cues"])
        self.assertIn(gate_motion["release_cue_id"], self.bank["cues"])
        self.assertEqual(
            self.bank["cues"][gate_motion["takes"][0]["cue_id"]]["loop"][0], 0
        )
        self.assertTrue(self.bank["events"]["gull"]["spatial"])

        mix = self.bank["mix"]
        self.assertEqual(
            set(mix["buses"]), {"master", "music", "ambience", "foley", "signal", "ui"}
        )
        self.assertIsNone(mix["buses"]["master"]["parent"])
        for bus_id in ("music", "ambience", "foley", "signal", "ui"):
            self.assertEqual(mix["buses"][bus_id]["parent"], "master")
        self.assertEqual(mix["max_voices"], 16)
        self.assertEqual(mix["profiles"]["A"], [])
        self.assertEqual(
            mix["profiles"]["B"],
            [
                {
                    "trigger": "gate_unlock",
                    "bus": "music",
                    "depth_db": -5.0,
                    "attack_frames": 1_680,
                    "hold_frames": 18_960,
                    "release_frames": 34_080,
                }
            ],
        )

        score = self.bank["scores"]["causeway"]
        self.assertEqual(set(score["stems"]), {"score", "pulse", "crest"})
        self.assertEqual(
            [section["id"] for section in score["sections"]], ["shore", "beyond"]
        )
        self.assertTrue(score["sections"][0]["loop"])
        self.assertFalse(score["sections"][1]["loop"])
        self.assertEqual(
            [
                (transition["from"], transition["to"])
                for transition in score["transitions"]
            ],
            [("shore", "beyond"), ("beyond", "shore")],
        )
        self.assertTrue(
            all(
                transition["quantize"] == "bar" and transition["fade_frames"] == 24_000
                for transition in score["transitions"]
            )
        )
        self.assertEqual(score["transitions"][0]["stinger_event_id"], "arrival")

    def test_replay_traces_resolve_hashes_and_contract_frames(self) -> None:
        expected_decisions = {
            "replay": [
                ("level", 330_240, 360_000, 1, "applied", 360_000),
                ("level", 700_800, 720_000, 0, "applied", 720_000),
            ],
            "replay_retreat": [
                ("level", 330_240, 360_000, 1, "cancelled", 345_000),
            ],
        }

        for scene_id, expected in expected_decisions.items():
            scene = self.bank["scenes"][scene_id]
            self.assertEqual(scene["id"], scene_id)
            self.assertEqual(scene["frames"], SCENE_FRAMES)
            trace_path = self.bank_dir / scene["trace"]
            trace_bytes = trace_path.read_bytes()
            trace = json.loads(trace_bytes)
            self.assertEqual(
                hashlib.sha256(trace_bytes).hexdigest(), scene["trace_sha256"]
            )
            self.assertEqual(trace["scene_id"], scene_id)
            self.assertEqual(trace["frames"], scene["frames"])
            if scene_id == "replay_retreat":
                self.assertEqual(
                    [marker["frame"] for marker in trace["markers"]],
                    [0, 345_000, 480_000, 534_720],
                )
                self.assertEqual(
                    [row["frame"] for row in trace["expected"]], [0, 345_000, 480_000]
                )
            else:
                self.assertEqual(
                    [row["frame"] for row in trace["expected"]],
                    [0, 360_000, 480_000, 720_000],
                )
            actual = [
                (
                    row["kind"],
                    row["request_frame"],
                    row["due_frame"],
                    row["value"],
                    row["status"],
                    row["resolved_frame"],
                )
                for row in trace["decisions"]
            ]
            self.assertEqual(actual, expected)

            footstep_rows = [
                row for row in trace["plays"] if row["event_id"] == "footstep"
            ]
            self.assertEqual(
                [row["frame"] for row in footstep_rows],
                [0, 30_000, 60_000, 66_000, 90_000],
            )
            self.assertEqual(
                [row["status"] for row in footstep_rows],
                ["played", "played", "played", "dropped", "played"],
            )
            self.assertEqual(footstep_rows[3]["reason"], "cooldown")

            event = self.bank["events"]["footstep"]
            count = 0
            previous_take_id = None
            last_accepted_frame = None
            for row in footstep_rows:
                if (
                    last_accepted_frame is not None
                    and row["frame"] - last_accepted_frame < event["cooldown_frames"]
                ):
                    self.assertEqual(row["status"], "dropped")
                    self.assertEqual(row["reason"], "cooldown")
                    continue
                take = _expected_take(
                    event,
                    row["params"],
                    scene["seed"],
                    row["emitter"],
                    count,
                    previous_take_id,
                )
                if take is None:
                    self.fail("footstep action has no eligible take")
                self.assertEqual(row["status"], "played")
                self.assertEqual(row["take_id"], take["id"])
                self.assertEqual(row["cue_id"], take["cue_id"])
                self.assertEqual(
                    row["asset_id"], self.bank["cues"][take["cue_id"]]["asset_id"]
                )
                count += 1
                previous_take_id = take["id"]
                last_accepted_frame = row["frame"]

    def test_two_generations_are_byte_identical(self) -> None:
        first = self.temp_dir / "deterministic_a"
        second = self.temp_dir / "deterministic_b"
        for output_dir in (first, second):
            subprocess.run(
                [sys.executable, str(GENERATOR), "--out", str(output_dir)],
                check=True,
                capture_output=True,
                text=True,
            )
        self.assertEqual(_tree_bytes(first), _tree_bytes(second))


if __name__ == "__main__":
    unittest.main()
