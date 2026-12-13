"""Verify the fixed replay against decoded PCM, its schedule and comparison evidence."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from tide.common import TideError
from tide.common.constants import CHANNELS, SAMPLE_RATE
from tide.review.wavio import read_pcm16

Doc = dict[str, Any]


@dataclass(frozen=True)
class FixedProof:
    frames: int = 960000
    trigger: int = 480000
    ramp: int = 1680
    hold_end: int = 20640
    release_end: int = 54720
    depth_db: float = -5.0
    entry: int = 360000
    release: int = 720000
    music: tuple[str, ...] = ("score", "pulse")
    unchanged: tuple[str, ...] = ("ambience", "steps", "gate")

    @property
    def end(self) -> int:
        return self.trigger + self.release_end

    def gain(self) -> np.ndarray:
        offset = np.arange(self.release_end)
        fraction = np.minimum(offset / self.ramp, 1.0)
        fraction[self.hold_end :] = (self.release_end - offset[self.hold_end :]) / (
            self.release_end - self.hold_end
        )
        return 10 ** (self.depth_db * fraction[:, None] / 20)


SPEC = FixedProof()
FULL = (0, SPEC.frames)
WINDOW = (SPEC.trigger, SPEC.end)
READ_ERRORS = (OSError, ValueError, KeyError, TypeError, TideError)


def _document(path: Path) -> Doc:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(f"Expected an object in {path}")
    return data


def _outside_count(mask: np.ndarray) -> int:
    return int(
        np.count_nonzero(mask[: SPEC.trigger]) + np.count_nonzero(mask[SPEC.end :])
    )


class _Proof:
    def __init__(self, review: Path):
        self.root = review.parent
        self.checks: list[Doc] = []
        self.issues: list[Doc] = []
        self.evidence: Doc = {"tails": "unavailable", "release_evidence": "unavailable"}
        self.paths: dict[str, dict[str, str]] = {"A": {}, "B": {}}
        self.audio: dict[str, dict[str, np.ndarray]] = {"A": {}, "B": {}}
        self.hashes: Doc = {"A": {}, "B": {}}

    def check(
        self,
        name: str,
        passed: bool,
        expected: Any,
        observed: Any,
        files: list[str],
        unit: str = "samples",
        span: tuple[int, int] = FULL,
        code: str = "CHECK_FAILED",
        unverified: bool = False,
        required: bool = True,
    ) -> None:
        item: Doc = {
            "id": name,
            "passed": passed,
            "expected": expected,
            "observed": observed,
            "unit": unit,
            "range": list(span),
            "files": files,
        }
        if unverified:
            item["status"] = "unverified"
        self.checks.append(item)
        if required and not passed:
            self.issues.append({**item, "code": code})

    def read_audio(self, review: Doc) -> None:
        expected = [SAMPLE_RATE, CHANNELS, 16, SPEC.frames]
        for profile in self.audio:
            for name in ("mix", *SPEC.music, *SPEC.unchanged):
                file = f"profiles.{profile}.{name}"
                try:
                    tracks = review["profiles"][profile]
                    file = tracks["mix"] if name == "mix" else tracks["layers"][name]
                    path = self.root / file
                    pcm = read_pcm16(path)
                    h = pcm.header
                    actual = [h.sample_rate, h.channels, h.bits, h.frames]
                    if actual == expected:
                        if name != "mix":
                            self.hashes[profile][name] = hashlib.sha256(
                                path.read_bytes()
                            ).hexdigest()
                        self.audio[profile][name] = pcm.samples
                        self.paths[profile][name] = file
                    self.check(
                        "wav_format",
                        actual == expected,
                        expected,
                        actual,
                        [file],
                        "Hz/ch/bits/frames",
                    )
                except READ_ERRORS as exc:
                    self.check(
                        "wav_format",
                        False,
                        expected,
                        str(exc),
                        [str(file)],
                        code="EVIDENCE_MISSING",
                    )

    def pair(self, name: str) -> list[str]:
        return [paths[name] for paths in self.paths.values()]

    def mixes(self) -> None:
        a, b = self.audio["A"]["mix"], self.audio["B"]["mix"]
        diff = a != b
        rows = np.flatnonzero(diff.any(axis=1))
        inside = int(np.count_nonzero(diff[slice(*WINDOW)]))
        outside = _outside_count(diff)
        self.evidence.update(
            first_diff_frame=int(rows[0]) if rows.size else None,
            last_diff_frame=int(rows[-1]) if rows.size else None,
            unequal_inside=inside,
            unequal_outside=outside,
        )
        energy = [
            float(np.sum(np.square(m[slice(*WINDOW)], dtype=float))) for m in (a, b)
        ]
        self.evidence["mix_delta_db"] = (
            10 * math.log10(energy[1] / energy[0]) if all(energy) else None
        )
        self.check(
            "mix_window",
            inside > 0 and outside == 0,
            {"inside": ">0", "outside": 0},
            {"inside": inside, "outside": outside},
            self.pair("mix"),
            span=WINDOW,
        )
        for profile, tracks in self.audio.items():
            total = np.zeros_like(a, dtype=np.int32)
            for name in (*SPEC.music, *SPEC.unchanged):
                total += tracks[name]
            error = int(np.abs(total.clip(-32768, 32767) - tracks["mix"]).max())
            self.check(
                f"sum_{profile}",
                error <= 3,
                "<=3",
                error,
                list(self.paths[profile].values()),
                "LSB",
            )

    def layers(self) -> None:
        a, b = self.audio.values()
        for name in SPEC.unchanged:
            count = int(np.count_nonzero(a[name] != b[name]))
            same = self.hashes["A"][name] == self.hashes["B"][name]
            self.check(
                f"same_{name}",
                count == 0 and same,
                {"unequal": 0, "same_hash": True},
                {"unequal": count, "same_hash": same},
                self.pair(name),
            )
        gain = SPEC.gain()
        errors = []
        hold = slice(SPEC.trigger + SPEC.ramp, SPEC.trigger + SPEC.hold_end)
        power = cross = 0.0
        for name in SPEC.music:
            outside = _outside_count(a[name] != b[name])
            error = float(
                np.abs(b[name][slice(*WINDOW)] - gain * a[name][slice(*WINDOW)]).max()
            )
            # Estimate hold gain across both layers without dividing by quiet samples.
            dry = a[name][hold].astype(float)
            power += float(np.sum(dry * dry))
            cross += float(np.sum(dry * b[name][hold]))
            errors.append(error)
            self.check(
                f"envelope_{name}",
                error <= 1.5 and outside == 0,
                {"max_error": 1.5, "outside": 0},
                {"max_error": error, "outside": outside},
                self.pair(name),
                "LSB",
            )
        self.evidence.update(
            min_gain_db=20 * math.log10(float(gain.min())),
            measured_hold_db=20 * math.log10(cross / power)
            if power and cross > 0
            else None,
            max_envelope_error_lsb=max(errors),
        )

    def comparison(self, path: Path) -> None:
        if not path.exists():
            self.evidence["comparison"] = "unavailable"
            return
        try:
            data = _document(path)
        except READ_ERRORS as exc:
            self.check(
                "comparison",
                False,
                "valid JSON",
                str(exc),
                [path.name],
                code="EVIDENCE_MISSING",
            )
            return
        self.evidence["tails"] = data.get("tails", "unavailable")
        keys = (
            "first_diff_frame",
            "last_diff_frame",
            "unequal_inside",
            "unequal_outside",
        )
        expected = {key: self.evidence[key] for key in keys}
        expected["max_outside_delta"] = 0
        for profile, hashes in self.hashes.items():
            for name, digest in hashes.items():
                expected[f"layer_sha256.{profile}.{name}"] = digest
        for key, value in expected.items():
            actual: Any = data
            try:
                for part in key.split("."):
                    actual = actual[part]
            except (KeyError, TypeError):
                self.check(
                    "comparison",
                    False,
                    value,
                    None,
                    [path.name],
                    key,
                    code="EVIDENCE_MISSING",
                )
                continue
            ok = actual == value and not isinstance(actual, bool)
            self.check(
                "comparison",
                ok,
                value,
                actual,
                [path.name],
                key,
                code="COMPARISON_MISMATCH",
            )

    def timing(
        self, trace: Path | None, bank: Path | None, review: Doc, required: bool
    ) -> None:
        files = [self.paths["A"]["pulse"]]
        if trace is None:
            self.check(
                "pulse_timing",
                False,
                "applied level decisions",
                "trace unavailable",
                files,
                "frames",
                code="EVIDENCE_MISSING",
                unverified=True,
                required=required,
            )
            return
        files.append(str(trace))
        try:
            schedule = _document(trace)
            decisions = schedule["decisions"]
            attack = _fade(decisions, 1, SPEC.entry)
            release = _fade(decisions, 0, SPEC.release)
            pulse = self.audio["A"]["pulse"]
            start = SPEC.release
            end = start + release
            tail = review.get("tail_frames", 0)
            if type(tail) is not int or not 0 <= tail <= SPEC.frames - end:
                raise ValueError("invalid tail_frames")
            observed: Doc = {
                "entry": SPEC.entry,
                "release": start,
                "fade_frames": [attack, release],
                "early": int(np.count_nonzero(pulse[: SPEC.entry])),
                "active": int(np.count_nonzero(pulse[SPEC.entry + attack : start])),
                "late": int(np.count_nonzero(pulse[end + tail :])),
            }
            ok = (
                not observed["early"]
                and observed["active"] > 0
                and not observed["late"]
            )
            stem = _stem(bank, schedule) if bank else None
            if stem is None:
                self.evidence["release_evidence"] = "decoded silence after fade only"
            else:
                files.append(str(stem.path))
                observed["static_gain_db"] = stem.gain_db
                error = _release_error(stem, pulse, release, tail)
                observed["max_error_lsb"] = error
                ok = ok and error <= 1.5
                self.evidence["release_evidence"] = "decoded stem with scheduled fade"
            self.check(
                "pulse_timing",
                ok,
                "scheduled pulse and silence",
                observed,
                files,
                "frames",
            )
        except READ_ERRORS as exc:
            self.check(
                "pulse_timing",
                False,
                [SPEC.entry, SPEC.release],
                str(exc),
                files,
                "frames",
                code="EVIDENCE_MISSING",
                unverified=True,
            )


def _fade(decisions: list[Doc], value: int, frame: int) -> int:
    matches = [
        d
        for d in decisions
        if isinstance(d, dict)
        and d.get("kind") == "level"
        and d.get("status") == "applied"
        and type(d.get("value")) is int
        and d["value"] == value
    ]
    if (
        len(matches) != 1
        or matches[0].get("resolved_frame") != frame
        or matches[0].get("due_frame") != frame
    ):
        raise ValueError(
            f"Expected applied level {value} at {frame}, observed {matches}"
        )
    decision = matches[0]
    fade = decision["fade_frames"]
    limit = SPEC.release if value else SPEC.frames
    if type(fade) is not int or not 0 <= fade <= limit - frame:
        raise ValueError(f"Invalid fade at {frame}: {fade}")
    if decision.get("fade_shape", "linear") != "linear":
        raise ValueError("Unsupported fade shape")
    return fade


@dataclass(frozen=True)
class _PulseStem:
    path: Path
    gain_db: float


def _stem(bank: Path, trace: Doc) -> _PulseStem | None:
    data = _document(bank)
    scores = data["scores"]
    if not isinstance(scores, dict):
        raise TypeError("Expected a score map")
    if "music" in trace:
        scores = {trace["music"]["score_id"]: scores[trace["music"]["score_id"]]}
    for score in scores.values():
        if "pulse" not in score["stems"]:
            continue
        stem = score["stems"]["pulse"]
        path = bank.parent / data["assets"][stem["asset_id"]]["path"]
        # The review layer includes static routing gain even in unducked profile A.
        gain_db = stem["gain_db"]
        buses = data["mix"]["buses"]
        bus = stem["bus"]
        seen = set()
        while bus is not None:
            if bus in seen:
                raise ValueError(f"Cycle in pulse bus route at {bus}")
            seen.add(bus)
            gain_db += buses[bus]["gain_db"]
            bus = buses[bus]["parent"]
        return _PulseStem(path, gain_db)
    return None


def _release_error(stem: _PulseStem, pulse: np.ndarray, fade: int, tail: int) -> float:
    pcm = read_pcm16(stem.path)
    if (
        pcm.header.sample_rate != SAMPLE_RATE
        or pcm.header.channels != CHANNELS
        or not pcm.header.frames
    ):
        raise ValueError("Invalid pulse stem format")
    frames = np.arange(SPEC.release, SPEC.release + fade + tail)
    gain = (
        np.maximum(0, 1 - np.arange(frames.size) / max(1, fade))
        if fade
        else np.zeros(frames.size)
    )
    static_gain = 10 ** (stem.gain_db / 20)
    expected = pcm.samples[frames % pcm.header.frames] * static_gain * gain[:, None]
    return float(np.abs(pulse[frames] - expected).max(initial=0))


def prove_duck(
    review: Path,
    *,
    trace: Path | None = None,
    bank: Path | None = None,
    require_trace: bool = True,
) -> Doc:
    """Check decoded audio and require pulse schedule evidence unless explicitly waived."""
    proof = _Proof(review)
    frames = {
        "total": SPEC.frames,
        "trigger": SPEC.trigger,
        "ramp_end": SPEC.trigger + SPEC.ramp,
        "hold_end": SPEC.trigger + SPEC.hold_end,
        "release_end": SPEC.end,
        "pulse_start": SPEC.entry,
        "pulse_release": SPEC.release,
    }
    try:
        data = _document(review)
        proof.read_audio(data)
        if not proof.issues:
            proof.mixes()
            proof.layers()
            proof.timing(trace, bank, data, require_trace)
            proof.comparison(review.parent / data.get("metrics", "comparison.json"))
    except READ_ERRORS as exc:
        proof.check(
            "review",
            False,
            "valid review",
            str(exc),
            [str(review)],
            code="EVIDENCE_MISSING",
        )
    return {
        "passed": not proof.issues,
        "frames": frames,
        "checks": proof.checks,
        "issues": proof.issues,
        "evidence": proof.evidence,
    }
