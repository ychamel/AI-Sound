"""AC4 evidence: replay the checked-in Tide Gate score through the real compile, schedule and render path.

Run: PYTHONPATH=. python tests/music/ac4_evidence.py
Prints one PASS/FAIL line per check and exits non-zero on any failure.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from tide.common import read_wav
from tide.music import (
    MusicTransport,
    compile_score,
    music_layers,
    render_stem,
    schedule,
    state_at,
)

PROJECT = Path(__file__).resolve().parents[2] / "examples" / "tide_gate"
SCORE = json.loads((PROJECT / "scores" / "causeway.json").read_text(encoding="utf-8"))
INITIAL = {"score_id": "causeway", "section": "shore", "level": 0}
FRAMES = 960_000
BAR = 120_000
FADE = 2_400
results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, bool(ok), detail))


def read_source(source_id: str):
    return read_wav(PROJECT / "sources" / f"{source_id}.wav")


def rms(audio: np.ndarray, start: int, end: int) -> float:
    return float(np.sqrt(np.mean(audio[start:end] ** 2))) if end > start else 0.0


def level(frame: int, value: int) -> dict:
    return {"frame": frame, "op": "level", "level": value}


def section(frame: int, target: str) -> dict:
    return {"frame": frame, "op": "section", "section": target}


def main() -> int:
    music = compile_score(SCORE)
    stems = {s: render_stem(SCORE, s, read_source) for s in SCORE["stems"]}
    check(
        "stems aligned",
        {a.shape for a in stems.values()} == {(music["frames"], 2)},
        f"shape {(music['frames'], 2)}",
    )

    # Levels 0/1/2 with bar quantization and the pause/late-request/retreat cases.
    actions = [
        level(330_240, 1),  # mid bar 2 -> bar 3 boundary 360000
        level(700_800, 2),  # -> 720000
        level(841_000, 0),  # -> 960000 (== frames: not applied inside the run)
        section(500_000, "beyond"),  # -> bar boundary 600000, stinger decision
        section(620_000, "shore"),  # beyond->shore, next bar boundary 720000
        {"frame": 640_000, "op": "cancel", "target": "section"},  # retreat cancel
    ]
    actions.sort(key=lambda a: a["frame"])
    rows = schedule(music, INITIAL, actions, FRAMES)
    by = {(r["kind"], r["request_frame"]): r for r in rows}
    check(
        "level boundaries bar-quantized",
        by[("level", 330_240)]["resolved_frame"] == 360_000
        and by[("level", 700_800)]["resolved_frame"] == 720_000
        and by[("level", 841_000)]["status"] == "pending",
        str([r["due_frame"] for r in rows if r["kind"] == "level"]),
    )
    sec = by[("section", 500_000)]
    check(
        "section on bar boundary with stinger",
        sec["resolved_frame"] == 600_000
        and sec["status"] == "applied"
        and sec.get("stinger_event_id") == "arrival",
        str({k: sec.get(k) for k in ("resolved_frame", "status", "stinger_event_id")}),
    )
    back = by[("section", 620_000)]
    check(
        "retreat cancelled before its boundary",
        back["status"] == "cancelled" and back["resolved_frame"] == 640_000,
        f"status {back['status']} at {back['resolved_frame']}",
    )
    after = state_at(music, INITIAL, rows, 700_000)
    check(
        "state after cancelled retreat stays in beyond",
        after["section"] == "beyond",
        str(after),
    )

    # Late requests: a request exactly on a boundary frame resolves to that frame.
    late = schedule(music, INITIAL, [level(360_000, 1)], FRAMES)
    check(
        "request on the boundary frame is due at that frame",
        late[0]["resolved_frame"] == 360_000,
        str(late[0]["resolved_frame"]),
    )

    # Layers: gate opens at the boundary frame, not before.
    layers = music_layers(music, stems, INITIAL, rows, FRAMES)
    pulse, score_stem = layers["pulse"], layers["score"]
    check(
        "pulse silent before its level opens",
        rms(pulse, 0, 360_000 - FADE) == 0.0
        and rms(pulse, 360_000 + FADE, 400_000) > 0,
        f"rms after {rms(pulse, 360_000 + FADE, 400_000):.4f}",
    )
    check(
        "crest gated until level 2",
        rms(layers["crest"], 0, 720_000 - FADE) == 0.0
        and rms(layers["crest"], 720_000 + FADE, 840_000) > 0,
    )
    check(
        "score stem audible from frame 0 at level 0",
        rms(score_stem, 0, BAR) > 0,
    )

    # No restart: a level change must not reset the section; the dry layer equals the
    # gated stem inside the open window (same samples, no re-trigger).
    shore_only = schedule(music, INITIAL, [level(330_240, 1)], FRAMES)
    plain = music_layers(music, stems, INITIAL, shore_only, FRAMES)["score"]
    check(
        "score stem identical with and without a level change (no restart)",
        np.array_equal(plain[:600_000], score_stem[:600_000]),
    )

    # Pause/resume through the transport: the stream position stays continuous.
    t = MusicTransport(music, INITIAL)
    t.advance(100_000)
    t.pause()
    t.advance(50_000)
    frozen = t.state()
    t.resume()
    t.advance(10_000)
    check(
        "pause freezes music time and resume continues",
        frozen["score_frame"] == 100_000 and t.state()["score_frame"] == 110_000,
        f"{frozen} -> {t.state()}",
    )

    # Transport replay equals the offline schedule.
    t2 = MusicTransport(music, INITIAL)
    for a in sorted(actions, key=lambda a: a["frame"]):
        t2.advance(a["frame"] - t2.frame)
        if a["op"] == "level":
            t2.request_level(a["level"])
        elif a["op"] == "section":
            t2.request_section(a["section"])
        else:
            t2.cancel(a["target"])
    t2.advance(FRAMES - 1 - t2.frame)
    check("transport replay equals schedule", t2.decisions() == rows)

    width = max(len(n) for n, _, _ in results)
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name:<{width}}  {detail}")
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
