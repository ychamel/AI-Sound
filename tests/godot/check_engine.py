"""Verify Dummy engine evidence from its rows, independently of TideObserver."""

import argparse
import hashlib
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

VECTORS = set("""
sched_quantize sched_supersede_retreat sched_late_request sched_section_wrap
sel_parity_replay voices_polyphony_steal voices_global_overflow
""".split())
LIVE = set("""
scene_replay_live rapid_unlock_spam rapid_surface_toggle quick_retreat pause_resume
zone_reversal sustain_interrupt moving_emitter seek_skip_restore clock_wrap
""".split())
TRANSITIONS = {"level_applied", "section_applied", "transition"}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def integer(row: dict, key: str, minimum: int | None = 0) -> int:
    value = row.get(key)
    require(type(value) is int and (minimum is None or value >= minimum), f"invalid {key}")
    return value


def label(row: dict, key: str) -> str:
    value = row.get(key)
    require(isinstance(value, str) and bool(value.strip()), f"missing {key}")
    return value


def check_play(row: dict, previous: dict, bank: dict | None) -> None:
    event_id = label(row, "event_id")
    key = (row["case"], event_id, label(row, "emitter"))
    require(isinstance(row.get("take_id"), str), "missing take_id")
    require(row.get("status") in ("played", "dropped"), "invalid play status")
    if row["status"] == "dropped":
        label(row, "reason")
        return
    take = label(row, "take_id")
    # The replay contract guarantees multiple takes on each footstep surface.
    avoidable = event_id == "footstep"
    if bank is not None:
        event = bank["events"][event_id]
        eligible = {
            item["id"]
            for item in event["takes"]
            if all(row["params"].get(k) == v for k, v in item.get("when", {}).items())
        }
        require(take in eligible, f"ineligible take {take}")
        avoidable = event["selection"] == "no_repeat" and len(eligible) > 1
    require(not avoidable or previous.get(key) != take, f"avoidable repeat {key} {take}")
    previous[key] = take


def transition_error(row: dict) -> int:
    require(row.get("measured") is True, "unmeasured transition")
    due = integer(row, "due_frame")
    require(integer(row, "request_frame") <= due, "backdated transition")
    observed = integer(row, "observed_frame")
    require(row["frame"] == observed, "frame differs from observed_frame")
    error = integer(row, "error_frames", None)
    require(error == observed - due, "inconsistent error_frames")
    return abs(error)


def verify(doc: dict, bank_bytes: bytes | None = None, case: str = "all") -> None:
    require(integer(doc, "version") == 1 and integer(doc, "sample_rate") == 48000, "wrong format")
    require(label(doc, "engine").startswith("Godot "), "missing engine version")
    clock = doc["clock"]
    label(clock, "source")
    require(doc["driver"] == clock["label"] == "Dummy", "expected labelled Dummy driver")
    digest = label(doc, "bank_sha256")
    require(re.fullmatch("[0-9a-f]{64}", digest) is not None, "invalid bank_sha256")
    bank = None
    if bank_bytes is not None:
        require(hashlib.sha256(bank_bytes).hexdigest() == digest, "wrong bank_sha256")
        bank = json.loads(bank_bytes)
    expected = LIVE | VECTORS if case == "all" else {case}
    tolerance = integer(clock, "audio_buffer_frames", 1) + integer(clock, "process_interval_frames")
    require(integer(clock, "tolerance_frames") == tolerance, "wrong clock tolerance")
    require(isinstance(doc["observations"], list), "missing observations")
    counts = Counter()
    applied = Counter()
    results = {}
    previous = {}
    errors = []
    peak = drops = steals = 0
    for row in doc["observations"]:
        name = label(row, "case")
        op = label(row, "op")
        require(name in expected, f"unexpected case {name}")
        integer(row, "wall_us")
        integer(row, "frame")
        require(row.get("vector", False) is (name in VECTORS), "incorrect vector label")
        if "orphans" in row:
            require(integer(row, "orphans") == 0, "orphan voice")
        if op == "play" or "voices" in row:
            require(integer(row, "voices") <= integer(row, "cap", 1), f"{name} exceeds cap")
        if op == "result":
            require(name not in results and row["status"] == "pass", f"{name} duplicate or failed")
            results[name] = row
            if name in LIVE - {"clock_wrap"}:
                require(integer(row, "orphans") == integer(row, "voices") == 0, f"{name} leaked")
        if name in VECTORS:
            require(not row.get("measured"), "vector marked measured")
            continue
        counts[name] += 1
        peak = max(peak, row.get("voices", 0))
        if op == "play":
            check_play(row, previous, bank)
            drops += row["status"] == "dropped"
            steals += bool(row.get("stolen"))
        if op in TRANSITIONS or row.get("measured"):
            errors.append(transition_error(row))
            applied[name] += 1
    require(results.keys() == expected, f"missing cases {sorted(expected - results.keys())}")
    for name, number in (("scene_replay_live", 2), ("zone_reversal", 2), ("pause_resume", 1)):
        if name in expected:
            require(applied[name] == number, f"{name} missing or extra transitions")
    if "clock_wrap" in results:
        wrap = results["clock_wrap"]
        require(0 < wrap["before_wrap"] <= wrap["after_wrap"] < wrap["frame"]
                and wrap["frame"] > wrap["loop_frames"] and wrap["regressions"] == 0,
                "transport did not advance across wrap")
    errors.sort()
    misses = sum(error > tolerance for error in errors)
    summary = doc["summary"]
    require(summary["counts"] == counts, "wrong case counts")
    metrics = {
        "transitions": len(errors),
        "tolerance_frames": tolerance,
        "worst_error_frames": max(errors, default=0),
        "p95_error_frames": errors[math.ceil(len(errors) * 0.95) - 1] if errors else 0,
        "misses": misses,
        "peak_voices": peak,
        "drops": drops,
        "steals": steals,
    }
    for key, value in metrics.items():
        require(integer(summary, key) == value, f"wrong summary {key}")
    mean = sum(errors) / len(errors) if errors else 0.0
    require(math.isclose(summary["mean_error_frames"], mean), "wrong mean error")
    require(misses == 0, f"{misses} transitions outside {tolerance} frames")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", type=Path)
    parser.add_argument("--bank", type=Path)
    parser.add_argument("--case", choices=sorted(LIVE | VECTORS | {"all"}), default="all")
    args = parser.parse_args()
    try:
        doc = json.loads(args.engine.read_bytes())
        verify(doc, args.bank.read_bytes() if args.bank else None, args.case)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"{args.engine} failed verification ({exc})", file=sys.stderr)
        return 1
    for row in doc["observations"]:
        if row["op"] == "result":
            print(f"{row['case']:30} verified")
    print(f"{'physical output latency':30} OPEN (Dummy)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
