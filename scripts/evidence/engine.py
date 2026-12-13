"""Verify sampled engine timing evidence against an exported game bank."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, TypeGuard

from tide.common import sha256_file

Doc = dict[str, Any]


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


def _tolerance(summary: Doc) -> tuple[object, float | None]:
    for key in ("tolerance_frames", "timing_tolerance_frames", "tolerance"):
        value = summary.get(key)
        if _number(value) and float(value) >= 0:
            return {key: value}, float(value)
        if isinstance(value, dict):
            frames = value.get("frames")
            if _number(frames) and float(frames) >= 0:
                return {key: value}, float(frames)
    return None, None


def verify(engine_json: Path, game_bank: Path) -> Doc:
    """Check engine.json measurements, summaries, and the exported game bank hash."""
    engine_json = Path(engine_json)
    game_bank = Path(game_bank)
    engine = _json(engine_json)
    checks: list[Doc] = []
    if not isinstance(engine, dict):
        _add(checks, "engine_document", type(engine).__name__, "JSON object", False)
        return {"status": "failed", "checks": checks}

    _add(checks, "engine_version", engine.get("version"), 1, engine.get("version") == 1)
    actual_bank_hash = sha256_file(game_bank)
    expected_bank_hash = engine.get("bank_sha256")
    _add(
        checks,
        "game_bank_sha256",
        expected_bank_hash,
        actual_bank_hash,
        isinstance(expected_bank_hash, str) and expected_bank_hash == actual_bank_hash,
    )

    clock = engine.get("clock")
    clock_ok = isinstance(clock, dict)
    source = clock.get("source") if isinstance(clock, dict) else None
    label = clock.get("label") if isinstance(clock, dict) else None
    clock_ok = (
        clock_ok
        and isinstance(source, str)
        and bool(source.strip())
        and isinstance(label, str)
        and bool(label.strip())
    )
    driver = engine.get("driver")
    driver_ok = isinstance(driver, str) and bool(driver.strip())
    _add(
        checks,
        "clock_source_and_label",
        {"source": source, "label": label},
        "nonempty source and label; Dummy output labelled by clock.label or driver",
        clock_ok,
    )
    _add(checks, "driver", driver, "nonempty driver", driver_ok)

    observations = engine.get("observations")
    observation_list = observations if isinstance(observations, list) else []
    observations_ok = bool(observation_list)
    observation_rows: list[Doc] = []
    measured_errors: list[float] = []
    measured_check_ok = observations_ok
    unmeasured_copy_rows: list[int] = []
    play_voices: list[float] = []
    if observations_ok:
        for index, row in enumerate(observation_list):
            if not isinstance(row, dict):
                observation_rows.append({"index": index, "valid": False})
                measured_check_ok = False
                continue
            required_ok = (
                isinstance(row.get("case"), str)
                and bool(row["case"].strip())
                and isinstance(row.get("op"), str)
                and bool(row["op"].strip())
                and _number(row.get("wall_us"))
                and float(row["wall_us"]) >= 0
                and _number(row.get("frame"))
                and float(row["frame"]) >= 0
            )
            row_observation: Doc = {
                "index": index,
                "case": row.get("case"),
                "op": row.get("op"),
                "wall_us": row.get("wall_us"),
                "frame": row.get("frame"),
                "required_fields_ok": required_ok,
            }
            measured = row.get("measured") is True
            if measured and "due_frame" in row:
                due = row.get("due_frame")
                observed = row.get("observed_frame")
                reported = row.get("error_frames")
                if _number(due) and _number(observed) and _number(reported):
                    computed = float(observed) - float(due)
                    transition_ok = math.isclose(
                        float(reported), computed, rel_tol=0.0, abs_tol=1e-9
                    )
                    measured_errors.append(float(reported))
                    row_observation["computed_error_frames"] = computed
                else:
                    computed = None
                    transition_ok = False
                row_observation["error_frames"] = reported
                row_observation["transition_ok"] = transition_ok
                measured_check_ok = measured_check_ok and transition_ok
            elif (
                row.get("measured") is not True
                and "due_frame" in row
                and "observed_frame" in row
            ):
                copied = row.get("observed_frame") == row.get("due_frame")
                if copied:
                    unmeasured_copy_rows.append(index)
                measured_check_ok = measured_check_ok and not copied
                row_observation["unmeasured_observed_equals_due"] = copied

            if row.get("op") == "play":
                voices, cap = row.get("voices"), row.get("cap")
                play_ok = (
                    isinstance(row.get("take_id"), str)
                    and (bool(row["take_id"]) or row.get("status") == "dropped")
                    and isinstance(row.get("status"), str)
                    and bool(row["status"])
                    and _number(voices)
                    and _number(cap)
                    and float(voices) >= 0
                    and float(cap) >= 0
                    and float(voices) <= float(cap)
                )
                row_observation["play_ok"] = play_ok
                measured_check_ok = measured_check_ok and play_ok
                if _number(voices):
                    play_voices.append(float(voices))
            observation_rows.append(row_observation)

    _add(
        checks,
        "observations",
        observation_rows,
        "nonempty rows with case/op/wall_us/frame",
        observations_ok
        and all(row.get("required_fields_ok", False) for row in observation_rows),
    )
    _add(
        checks,
        "measured_transitions_and_plays",
        {
            "measured_errors": measured_errors,
            "unmeasured_copied_due_rows": unmeasured_copy_rows,
        },
        "consistent measured errors; unmeasured rows excluded; valid play voice counts",
        measured_check_ok,
    )

    summary_value = engine.get("summary")
    summary_ok = isinstance(summary_value, dict)
    summary = summary_value if isinstance(summary_value, dict) else {}
    tolerance_evidence, tolerance = _tolerance(summary)
    required_summary = all(
        key in summary for key in ("worst_error_frames", "peak_voices", "misses")
    )
    _add(
        checks,
        "summary_fields",
        {
            key: summary.get(key)
            for key in ("worst_error_frames", "peak_voices", "misses")
        },
        "worst_error_frames, peak_voices, misses, and timing tolerance",
        summary_ok and required_summary and tolerance is not None,
    )

    worst = max((abs(error) for error in measured_errors), default=0.0)
    reported_worst = summary.get("worst_error_frames")
    worst_ok = _number(reported_worst) and math.isclose(
        float(reported_worst), worst, rel_tol=0.0, abs_tol=1e-9
    )
    _add(
        checks,
        "worst_error_frames",
        {"recomputed": worst, "reported": reported_worst},
        worst,
        worst_ok,
    )

    expected_misses = (
        sum(abs(error) > tolerance for error in measured_errors)
        if tolerance is not None
        else None
    )
    reported_misses = summary.get("misses")
    misses_ok = (
        expected_misses is not None
        and _number(reported_misses)
        and float(reported_misses) == expected_misses
    )
    _add(
        checks,
        "misses",
        {
            "recomputed": expected_misses,
            "reported": reported_misses,
            "tolerance": tolerance_evidence,
        },
        expected_misses,
        misses_ok,
    )

    expected_peak = max(play_voices, default=0.0)
    reported_peak = summary.get("peak_voices")
    peak_ok = _number(reported_peak) and float(reported_peak) == expected_peak
    _add(
        checks,
        "peak_voices",
        {"recomputed": expected_peak, "reported": reported_peak},
        expected_peak,
        peak_ok,
    )

    ok = all(check["ok"] for check in checks)
    return {"status": "verified" if ok else "failed", "checks": checks}
