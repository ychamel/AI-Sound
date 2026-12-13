"""Validate sampled engine observations against the exported game bank."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tide.common.constants import SAMPLE_RATE
from tide.common.hashing import sha256_file

Doc = dict[str, Any]


class _Evidence:
    def __init__(self, path: Path):
        self.path = path
        self.issues: list[Doc] = []
        self.cases: set[str] = set()
        self.errors: list[int] = []
        self.voices: list[int] = []
        self.tolerance = 0
        self.dummy = False

    def fail(
        self,
        code: str,
        message: str,
        value: object,
        threshold: object,
        unit: str = "field",
        frame: int | None = None,
    ) -> None:
        self.issues.append(
            {
                "code": code,
                "message": message,
                "file": str(self.path),
                "range": [frame, frame + 1] if frame is not None else [0, 0],
                "value": value,
                "threshold": threshold,
                "unit": unit,
            }
        )

    def field(
        self,
        obj: Doc,
        key: str,
        kind: type,
        prefix: str = "",
        *,
        expected: object = None,
    ) -> Any:
        value = obj.get(key)
        valid = type(value) is kind
        if valid and isinstance(value, str):
            valid = bool(value.strip()) or (
                key == "take_id" and obj.get("status") == "dropped"
            )
        if valid and isinstance(value, int) and key != "error_frames":
            valid = value >= 0
        if not valid or (expected is not None and value != expected):
            self.fail(
                "ENGINE_FIELD",
                f"Invalid or missing {prefix}{key}",
                value,
                expected if expected is not None else kind.__name__,
            )
            return None
        return value

    def binding(self, doc: Doc, bank: Path | None) -> None:
        supplied = self.field(doc, "bank_sha256", str)
        try:
            if bank is None:
                raise ValueError
            data = json.loads(bank.read_bytes())
            if not isinstance(data, dict) or data.get("use") != "game":
                raise ValueError
            digest = sha256_file(bank)
        except (OSError, ValueError):
            self.fail(
                "ENGINE_BANK_UNBOUND",
                "Supply the exported game bank",
                str(bank) if bank else None,
                "game bank.json",
                "file",
            )
            return
        if supplied != digest:
            self.fail(
                "ENGINE_BANK_HASH",
                "Engine evidence belongs to a different bank",
                supplied,
                digest,
                "SHA-256",
            )

    def metadata(self, doc: Doc) -> None:
        self.field(doc, "version", int, expected=1)
        self.field(doc, "sample_rate", int, expected=SAMPLE_RATE)
        self.field(doc, "engine", str)
        driver = (self.field(doc, "driver", str) or "").lower()
        clock = self.field(doc, "clock", dict) or {}
        self.field(clock, "source", str, "clock.")
        label = self.field(clock, "label", str, "clock.") or ""
        for token in ("dummy", "headless", "simulated"):
            if token in driver:
                self.dummy = True
                if token not in label.lower():
                    self.fail(
                        "ENGINE_CLOCK_LABEL",
                        "Identify the driver in clock.label",
                        label,
                        token,
                    )

    def observation(self, row: Any, index: int) -> None:
        prefix = f"observations[{index}]."
        if not isinstance(row, dict):
            self.fail("ENGINE_FIELD", f"Invalid {prefix}", row, "object")
            return
        case = self.field(row, "case", str, prefix)
        op = self.field(row, "op", str, prefix)
        self.field(row, "wall_us", int, prefix)
        frame = self.field(row, "frame", int, prefix)
        for key in ("vector", "measured"):
            if key in row:
                self.field(row, key, bool, prefix)
        vector = row.get("kind") == "vector" or row.get("vector") is True
        play = op == "play" or "take_id" in row
        transition = (
            op == "transition"
            or "observed_frame" in row
            or "error_frames" in row
            or ("due_frame" in row and not play)
        )
        if play:
            for key in ("event_id", "emitter", "status", "take_id"):
                self.field(row, key, str, prefix)
            voices = self.field(row, "voices", int, prefix)
            cap = self.field(row, "cap", int, prefix)
            if voices is not None and cap is not None and voices > cap:
                self.fail(
                    "ENGINE_VOICE_CAP",
                    prefix + "voices exceed cap",
                    voices,
                    cap,
                    "voices",
                    frame,
                )
            if not vector and voices is not None:
                self.voices.append(voices)
        if vector or (transition and row.get("measured") is not True):
            return
        if case:
            self.cases.add(case)
        if transition or (
            row.get("measured") is True and not play and "request_frame" in row
        ):
            self.transition(row, prefix, frame)

    def transition(self, row: Doc, prefix: str, frame: int | None) -> None:
        self.field(row, "request_frame", int, prefix)
        due = self.field(row, "due_frame", int, prefix)
        observed = self.field(row, "observed_frame", int, prefix)
        error = self.field(row, "error_frames", int, prefix)
        if due is None or observed is None:
            return
        actual = observed - due
        if error != actual:
            self.fail(
                "ENGINE_ERROR_FRAMES",
                prefix + "error_frames must equal observed minus due",
                error,
                actual,
                "frames",
                frame,
            )
        self.errors.append(abs(actual))
        if abs(actual) > self.tolerance:
            self.fail(
                "ENGINE_TIMING",
                prefix + "transition outside tolerance",
                abs(actual),
                self.tolerance,
                "frames",
                frame,
            )

    def verify(self, doc: Doc, bank: Path | None) -> Doc:
        self.metadata(doc)
        self.binding(doc, bank)
        summary = self.field(doc, "summary", dict) or {}
        self.tolerance = self.field(summary, "tolerance_frames", int, "summary.") or 0
        for index, row in enumerate(self.field(doc, "observations", list) or []):
            self.observation(row, index)
        if not self.errors:
            self.fail(
                "ENGINE_NO_MEASUREMENTS",
                "Supply sampled transitions",
                0,
                ">=1",
                "transitions",
            )
        actual = {
            "worst_error_frames": max(self.errors, default=0),
            "peak_voices": max(self.voices, default=0),
            "misses": sum(error > self.tolerance for error in self.errors),
        }
        for key, value in actual.items():
            reported = self.field(summary, key, int, "summary.")
            if reported is not None and reported != value:
                self.fail(
                    "ENGINE_SUMMARY",
                    f"summary.{key} differs from observations",
                    reported,
                    value,
                    key,
                )
        return dict(
            actual,
            cases=len(self.cases),
            transitions=len(self.errors),
            plays=len(self.voices),
            tolerance_frames=self.tolerance,
            dummy_driver=self.dummy,
        )


def check_engine(engine_json: Path | None, game_bank_json: Path | None = None) -> Doc:
    """Recompute timing and voice metrics, excluding scheduler vectors."""
    if engine_json is None:
        return {"status": "OPEN", "reason": "no engine.json supplied"}
    evidence = _Evidence(engine_json)
    summary: Doc = {}
    try:
        doc = json.loads(engine_json.read_bytes())
        if not isinstance(doc, dict):
            raise TypeError("expected an object")
    except (OSError, ValueError, TypeError) as error:
        evidence.fail(
            "ENGINE_FIELD", "Cannot read engine evidence", str(error), "JSON object"
        )
    else:
        summary = evidence.verify(doc, game_bank_json)
    return {
        "status": "checked",
        "passed": not evidence.issues,
        "issues": evidence.issues,
        "summary": summary,
    }
