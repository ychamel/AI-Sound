"""Prove the fixed A/B audio comparison from rendered WAVs and its replay trace."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, TypeGuard

import numpy as np

from tide.common import SAMPLE_RATE, sha256_file
from tide.common.wav import read_wav

Doc = dict[str, Any]
_LAYERS = ("score", "pulse", "ambience", "steps", "gate")
_FRAMES = 960_000
_WINDOW = 54_720


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _add(
    checks: list[Doc], name: str, observed: object, expected: object, ok: bool
) -> None:
    checks.append(
        {"name": name, "observed": observed, "expected": expected, "ok": bool(ok)}
    )


def _number(value: object) -> TypeGuard[int | float]:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _breakpoint_nodes(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Expand parallel `frames`/`db` lists (attack end, hold end, release end) into point nodes."""
    derived: list[dict[str, Any]] = []
    for node in nodes:
        frames, db = node.get("frames"), node.get("db")
        if not (
            isinstance(frames, list)
            and isinstance(db, list)
            and len(frames) == len(db) == 4
            and all(_number(v) for v in (*frames, *db))
        ):
            continue
        derived.append({"frame": frames[1], "db": db[1]})
        if db[1] == db[2] == -5 and db[3] == 0:
            derived.append(
                {
                    "hold_frames": frames[2] - frames[1],
                    "release_frames": frames[3] - frames[2],
                }
            )
    return derived


def _gain_evidence(gain: object, attack_frame: int) -> tuple[object, bool]:
    """Find the required gain point and durations in either keyed or point-list evidence."""
    if not isinstance(gain, (dict, list)):
        return gain, False

    nodes: list[dict[str, Any]] = []

    def visit(value: object) -> None:
        if isinstance(value, dict):
            nodes.append(value)
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(gain)
    nodes.extend(_breakpoint_nodes(nodes))
    point_ok = False
    for node in nodes:
        frame = node.get("frame", node.get("at_frame"))
        db = node.get("db", node.get("gain_db"))
        if (
            frame == attack_frame
            and _number(db)
            and math.isclose(float(db), -5.0, abs_tol=1e-9)
        ):
            point_ok = True

    def has_value(keys: tuple[str, ...], expected: int) -> bool:
        for node in nodes:
            for key in keys:
                value = node.get(key)
                if _number(value) and float(value) == expected:
                    return True
        return False

    hold_ok = has_value(("hold_frames", "hold_length_frames"), 18_960)
    release_ok = has_value(("release_frames", "release_length_frames"), 34_080)
    observed = {
        "gain": gain,
        "attack_end_db": -5.0 if point_ok else None,
        "hold_frames": 18_960 if hold_ok else None,
        "release_frames": 34_080 if release_ok else None,
    }
    return observed, point_ok and hold_ok and release_ok


def _read_trace_path(
    review_json: Path, target: object, explicit: Path | None
) -> tuple[Path | None, bool]:
    if not isinstance(target, str) or not target.startswith("scene:") or not target[6:]:
        return None, False
    scene_id = target[6:]
    if "/" in scene_id or "\\" in scene_id or scene_id in {".", ".."}:
        return None, False
    if explicit is not None:
        path = Path(explicit)
        return (path if path.is_absolute() else review_json.parent / path), True
    return review_json.parent.parent / "bank" / "traces" / f"{scene_id}.json", True


def _int16_wav(path: Path) -> tuple[int, np.ndarray]:
    rate, audio = read_wav(path)
    return rate, np.rint(audio.astype(np.float64) * 32768.0).astype(np.int32)


def prove(review_json: Path, trace: Path | None = None) -> Doc:
    """Check fixed proof review audio, comparison metrics, and its scene decisions."""
    review_json = Path(review_json)
    review = _json(review_json)
    checks: list[Doc] = []
    if not isinstance(review, dict):
        _add(checks, "review_document", type(review).__name__, "JSON object", False)
        return {"status": "failed", "checks": checks}
    review_header_ok = all(
        review.get(key) == expected
        for key, expected in (
            ("version", 1),
            ("sample_rate", SAMPLE_RATE),
            ("frames", _FRAMES),
        )
    )
    _add(
        checks,
        "review_header",
        {key: review.get(key) for key in ("version", "sample_rate", "frames")},
        {"version": 1, "sample_rate": SAMPLE_RATE, "frames": _FRAMES},
        review_header_ok,
    )

    profiles = review.get("profiles")
    profile_ok = isinstance(profiles, dict) and all(
        isinstance(profiles.get(name), dict)
        and isinstance(profiles[name].get("layers"), dict)
        and all(
            isinstance(profiles[name]["layers"].get(layer), str) for layer in _LAYERS
        )
        and isinstance(profiles[name].get("mix"), str)
        for name in ("A", "B")
    )
    _add(
        checks,
        "review_profiles",
        bool(profile_ok),
        "profiles A and B with five layers and mix",
        profile_ok,
    )

    references: dict[str, dict[str, str]] = {"A": {}, "B": {}}
    paths: set[str] = set()
    if profile_ok:
        profile_documents = profiles if isinstance(profiles, dict) else {}
        for profile in ("A", "B"):
            profile_document = profile_documents[profile]
            references[profile]["mix"] = profile_document["mix"]
            references[profile].update(profile_document["layers"])
            paths.update(references[profile].values())
    _add(
        checks,
        "review_file_references",
        sum(len(refs) for refs in references.values()),
        "12 WAV references (unchanged layers may share files)",
        profile_ok and len(references["A"]) + len(references["B"]) == 12,
    )

    decoded: dict[str, dict[str, np.ndarray]] = {"A": {}, "B": {}}
    hashes: dict[str, dict[str, str]] = {"A": {}, "B": {}}
    file_observations: list[Doc] = []
    if profile_ok:
        loaded: dict[str, tuple[int, np.ndarray, str]] = {}
        for relpath in sorted(paths):
            wav_path = (review_json.parent / relpath).resolve()
            rate, pcm = _int16_wav(wav_path)
            file_hash = sha256_file(wav_path)
            loaded[relpath] = (rate, pcm, file_hash)
        for profile in ("A", "B"):
            for key, relpath in references[profile].items():
                rate, pcm, file_hash = loaded[relpath]
                decoded[profile][key] = pcm
                if key != "mix":
                    hashes[profile][key] = file_hash
                file_observations.append(
                    {
                        "profile": profile,
                        "file": relpath,
                        "rate": rate,
                        "frames": int(pcm.shape[0]),
                        "channels": int(pcm.shape[1]),
                    }
                )
        files_ok = all(
            row["rate"] == SAMPLE_RATE
            and row["frames"] == _FRAMES
            and row["channels"] == 2
            for row in file_observations
        )
    else:
        files_ok = False
    _add(
        checks,
        "wav_format_and_length",
        file_observations,
        {
            "references": 12,
            "sample_rate": SAMPLE_RATE,
            "frames": _FRAMES,
            "channels": 2,
        },
        files_ok,
    )

    metrics_rel = review.get("metrics")
    metrics_path = (
        (review_json.parent / metrics_rel).resolve()
        if isinstance(metrics_rel, str)
        else None
    )
    metrics = _json(metrics_path) if metrics_path is not None else {}
    comparison_header_ok = isinstance(metrics, dict) and all(
        metrics.get(key) == expected
        for key, expected in (
            ("version", 1),
            ("sample_rate", SAMPLE_RATE),
            ("frames", _FRAMES),
        )
    )
    _add(
        checks,
        "comparison_header",
        {key: metrics.get(key) for key in ("version", "sample_rate", "frames")}
        if isinstance(metrics, dict)
        else metrics,
        {"version": 1, "sample_rate": SAMPLE_RATE, "frames": _FRAMES},
        comparison_header_ok,
    )
    expected_hashes = metrics.get("layer_sha256") if isinstance(metrics, dict) else None
    hashes_ok = isinstance(expected_hashes, dict)
    if isinstance(expected_hashes, dict):
        for profile in ("A", "B"):
            profile_expected = expected_hashes.get(profile)
            if not isinstance(profile_expected, dict):
                hashes_ok = False
                continue
            for layer in _LAYERS:
                if profile_expected.get(layer) != hashes[profile].get(layer):
                    hashes_ok = False
    _add(checks, "layer_sha256", expected_hashes, hashes, hashes_ok)

    untouched_observations: dict[str, int] = {}
    untouched_ok = True
    for layer in ("steps", "gate", "ambience"):
        if layer not in decoded["A"] or layer not in decoded["B"]:
            untouched_ok = False
            continue
        if decoded["A"][layer].shape != decoded["B"][layer].shape:
            untouched_observations[layer] = -1
            untouched_ok = False
            continue
        count = int(np.count_nonzero(decoded["A"][layer] != decoded["B"][layer]))
        untouched_observations[layer] = count
        untouched_ok = untouched_ok and count == 0
    _add(
        checks,
        "untouched_layers_identical",
        untouched_observations,
        {"steps": 0, "gate": 0, "ambience": 0},
        untouched_ok,
    )

    sum_observations: dict[str, int | None] = {}
    sums_ok = profile_ok and all(
        "mix" in decoded[p] and all(k in decoded[p] for k in _LAYERS)
        for p in ("A", "B")
    )
    if sums_ok:
        sums_ok = all(
            decoded[p]["mix"].shape == (_FRAMES, 2)
            and all(decoded[p][layer].shape == (_FRAMES, 2) for layer in _LAYERS)
            for p in ("A", "B")
        )
    if sums_ok:
        for profile in ("A", "B"):
            layer_sum = np.zeros_like(decoded[profile]["mix"], dtype=np.int32)
            for layer in _LAYERS:
                layer_sum += decoded[profile][layer]
            error = int(np.max(np.abs(decoded[profile]["mix"] - layer_sum)))
            sum_observations[profile] = error
            sums_ok = sums_ok and error <= 3
    else:
        sum_observations = {"A": None, "B": None}
    _add(
        checks,
        "mix_equals_layer_sum",
        sum_observations,
        "maximum error <= 3 LSB",
        sums_ok,
    )

    mix_counts: dict[str, int] = {"inside": 0, "outside": 0}
    mix_frames: dict[str, int | None] = {"first": None, "last": None}
    outside_delta = float("inf")
    window_start = 480_000
    window_end = 534_720
    mix_comparison_ok = all("mix" in decoded[p] for p in ("A", "B"))
    if mix_comparison_ok and decoded["A"]["mix"].shape == decoded["B"]["mix"].shape:
        mix_diff = decoded["A"]["mix"] != decoded["B"]["mix"]
        frame_diff = np.any(mix_diff, axis=1)
        valid_window = decoded["A"]["mix"].shape[0] == _FRAMES
        if valid_window:
            inside = mix_diff[window_start:window_end]
            outside_mask = np.ones(frame_diff.shape[0], dtype=bool)
            outside_mask[window_start:window_end] = False
            mix_counts["inside"] = int(np.count_nonzero(inside))
            mix_counts["outside"] = int(np.count_nonzero(mix_diff[outside_mask]))
            changed_frames = np.flatnonzero(frame_diff & ~outside_mask)
            mix_frames["first"] = (
                int(changed_frames[0]) if changed_frames.size else None
            )
            mix_frames["last"] = (
                int(changed_frames[-1]) if changed_frames.size else None
            )
            outside_delta = (
                float(
                    np.max(
                        np.abs(
                            decoded["A"]["mix"][outside_mask].astype(np.float64)
                            - decoded["B"]["mix"][outside_mask].astype(np.float64)
                        )
                    )
                    / 32768.0
                )
                if np.any(outside_mask)
                else 0.0
            )
            mix_comparison_ok = mix_counts["inside"] > 0 and mix_counts["outside"] == 0
    else:
        mix_comparison_ok = False
    metric_diff_ok = (
        isinstance(metrics, dict)
        and metrics.get("unequal_inside") == mix_counts["inside"]
        and metrics.get("unequal_outside") == mix_counts["outside"]
        and metrics.get("first_diff_frame") == mix_frames["first"]
        and metrics.get("last_diff_frame") == mix_frames["last"]
        and _number(metrics.get("max_outside_delta"))
        and math.isclose(
            float(metrics.get("max_outside_delta", math.inf)),
            outside_delta,
            abs_tol=1e-12,
        )
    )
    _add(
        checks,
        "mix_difference_window",
        {**mix_counts, **mix_frames, "max_outside_delta": outside_delta},
        {
            "inside": "> 0",
            "outside": 0,
            "first_diff_frame": "comparison.json",
            "last_diff_frame": "comparison.json",
            "max_outside_delta": "comparison.json",
        },
        mix_comparison_ok and metric_diff_ok,
    )

    target = review.get("target")
    trace_path, target_ok = _read_trace_path(review_json, target, trace)
    _add(checks, "scene_trace_target", target, "scene:<scene_id>", target_ok)
    trace_doc = _json(trace_path) if trace_path is not None else {}
    scene_id = (
        target[6:] if isinstance(target, str) and target.startswith("scene:") else None
    )
    trace_header_ok = (
        isinstance(trace_doc, dict)
        and trace_doc.get("version") == 1
        and trace_doc.get("scene_id") == scene_id
        and trace_doc.get("sample_rate") == SAMPLE_RATE
        and trace_doc.get("frames") == _FRAMES
    )
    _add(
        checks,
        "trace_header",
        {
            key: trace_doc.get(key)
            for key in ("version", "scene_id", "sample_rate", "frames")
        }
        if isinstance(trace_doc, dict)
        else trace_doc,
        {
            "version": 1,
            "scene_id": scene_id,
            "sample_rate": SAMPLE_RATE,
            "frames": _FRAMES,
        },
        trace_header_ok,
    )
    decisions = trace_doc.get("decisions") if isinstance(trace_doc, dict) else None
    plays = trace_doc.get("plays") if isinstance(trace_doc, dict) else None
    level_rows = (
        [
            row
            for row in decisions
            if isinstance(row, dict) and row.get("kind") == "level"
        ]
        if isinstance(decisions, list)
        else []
    )
    expected_levels = [(330_240, 1, 360_000), (700_800, 0, 720_000)]
    level_observations: list[Doc] = []
    for request_frame, value, resolved_frame in expected_levels:
        match = next(
            (
                row
                for row in level_rows
                if row.get("request_frame") == request_frame
                and row.get("value") == value
            ),
            None,
        )
        observed = (
            None
            if match is None
            else {
                "request_frame": match.get("request_frame"),
                "value": match.get("value"),
                "status": match.get("status"),
                "resolved_frame": match.get("resolved_frame"),
            }
        )
        level_observations.append(
            observed or {"request_frame": request_frame, "missing": True}
        )
        if (
            match is None
            or match.get("status") != "applied"
            or match.get("resolved_frame") != resolved_frame
        ):
            target_ok = False
    level_ok = len(level_observations) == len(expected_levels) and all(
        observed.get("status") == "applied"
        and observed.get("resolved_frame") == expected[2]
        for observed, expected in zip(level_observations, expected_levels)
    )
    _add(
        checks,
        "level_decisions",
        level_observations,
        [
            {"request_frame": 330_240, "value": 1, "resolved_frame": 360_000},
            {"request_frame": 700_800, "value": 0, "resolved_frame": 720_000},
        ],
        level_ok,
    )

    gate_plays = (
        [
            row
            for row in plays
            if isinstance(row, dict)
            and row.get("event_id") == "gate_unlock"
            and row.get("status") == "played"
        ]
        if isinstance(plays, list)
        else []
    )
    gate_frame = gate_plays[0].get("frame") if len(gate_plays) == 1 else None
    gate_frame_int = (
        gate_frame
        if isinstance(gate_frame, int) and not isinstance(gate_frame, bool)
        else None
    )
    gate_ok = len(gate_plays) == 1 and gate_frame_int == 480_000
    _add(checks, "gate_unlock_frame", gate_frame, 480_000, gate_ok)

    envelope_observed: dict[str, int | None] = {
        "score_max_error_lsb": None,
        "pulse_max_error_lsb": None,
    }
    envelope_ok = gate_ok and all(
        layer in decoded["A"] and layer in decoded["B"] for layer in ("score", "pulse")
    )
    if envelope_ok and gate_frame_int is not None:
        envelope_ok = all(
            decoded[p][layer].shape == (_FRAMES, 2)
            for p in ("A", "B")
            for layer in ("score", "pulse")
        )
    if envelope_ok and gate_frame_int is not None:
        t = gate_frame_int
        positions = np.arange(_FRAMES, dtype=np.float64)
        db = np.zeros(_FRAMES, dtype=np.float64)
        attack_end = t + 1_680
        hold_end = t + 20_640
        release_end = t + _WINDOW
        attack_mask = (positions >= t) & (positions < attack_end)
        db[attack_mask] = -5.0 * (positions[attack_mask] - t) / 1_680
        hold_mask = (positions >= attack_end) & (positions < hold_end)
        db[hold_mask] = -5.0
        release_mask = (positions >= hold_end) & (positions < release_end)
        db[release_mask] = -5.0 * (1.0 - (positions[release_mask] - hold_end) / 34_080)
        gain = 10.0 ** (db / 20.0)
        for layer in ("score", "pulse"):
            expected_pcm = np.rint(
                decoded["A"][layer].astype(np.float64) * gain[:, None]
            ).astype(np.int32)
            max_error = int(np.max(np.abs(decoded["B"][layer] - expected_pcm)))
            envelope_observed[f"{layer}_max_error_lsb"] = max_error
            envelope_ok = envelope_ok and max_error <= 2
    _add(
        checks,
        "duck_gain_envelope",
        envelope_observed,
        "score and pulse <= 2 LSB per sample",
        envelope_ok,
    )

    gain_source = (
        {
            "gain": metrics.get("gain", metrics.get("gain_observations")),
            "hold_frames": metrics.get("hold_frames"),
            "release_frames": metrics.get("release_frames"),
        }
        if isinstance(metrics, dict)
        else None
    )
    attack_frame = gate_frame + 1_680 if isinstance(gate_frame, int) else -1
    gain_observed, gain_ok = _gain_evidence(gain_source, attack_frame)
    required_metrics_ok = (
        isinstance(metrics, dict) and "peak_dbfs" in metrics and "wet_tails" in metrics
    )
    _add(
        checks,
        "gain_observations",
        gain_observed,
        {"attack_end_db": -5, "hold_frames": 18_960, "release_frames": 34_080},
        gain_ok and required_metrics_ok,
    )

    pulse_observed: dict[str, int | None] = {
        "before_entry_peak_lsb": None,
        "active_peak_lsb": None,
        "after_release_nonzero_samples": None,
        "release_fade_frames": None,
    }
    pulse_ok = "pulse" in decoded["A"] and decoded["A"]["pulse"].shape == (_FRAMES, 2)
    if pulse_ok and len(level_rows) >= 2:
        pulse = decoded["A"]["pulse"]
        active_frame = 360_000
        release = next(
            (row for row in level_rows if row.get("request_frame") == 700_800), {}
        )
        release_frame = release.get("resolved_frame")
        fade_frames = release.get("fade_frames")
        pulse_observed["before_entry_peak_lsb"] = int(
            np.max(np.abs(pulse[:active_frame]))
        )
        pulse_observed["active_peak_lsb"] = int(
            np.max(np.abs(pulse[active_frame:480_000]))
        )
        pulse_observed["release_fade_frames"] = (
            fade_frames if isinstance(fade_frames, int) else None
        )
        if (
            isinstance(release_frame, int)
            and isinstance(fade_frames, int)
            and fade_frames >= 0
            and 0 <= release_frame <= _FRAMES
            and release_frame + fade_frames <= _FRAMES
        ):
            fade_end = release_frame + fade_frames
            before_entry_peak = int(np.max(np.abs(pulse[:active_frame])))
            active_peak = int(np.max(np.abs(pulse[active_frame:480_000])))
            after_release_nonzero = int(np.count_nonzero(pulse[fade_end:]))
            pulse_observed["before_entry_peak_lsb"] = before_entry_peak
            pulse_observed["active_peak_lsb"] = active_peak
            pulse_observed["after_release_nonzero_samples"] = after_release_nonzero
            pulse_ok = (
                before_entry_peak == 0
                and active_peak >= 100
                and after_release_nonzero == 0
            )
        else:
            pulse_ok = False
    else:
        pulse_ok = False
    _add(
        checks,
        "pulse_level_lifecycle",
        pulse_observed,
        {
            "before_entry_peak_lsb": 0,
            "active_peak_lsb": ">= 100",
            "after_release_nonzero_samples": 0,
            "release_resolved_frame": 720_000,
        },
        pulse_ok,
    )

    ok = all(check["ok"] for check in checks)
    return {"status": "verified" if ok else "failed", "checks": checks}
