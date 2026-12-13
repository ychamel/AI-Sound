"""Build a deterministic stereo scene independently of the proof implementation."""

import hashlib
import json
import wave
from pathlib import Path

import numpy as np

from tide.common.constants import CHANNELS, SAMPLE_RATE


def write_wave(path: Path, samples: np.ndarray) -> str:
    with wave.open(str(path), "wb") as wav:
        wav.setparams((CHANNELS, 2, SAMPLE_RATE, 0, "NONE", ""))
        wav.writeframes(samples.astype("<i2").tobytes())
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pulse_stem(frames: int) -> np.ndarray:
    phase = np.arange(frames)[:, None] * (2 * np.pi / SAMPLE_RATE)
    return 3200 * np.sin(phase * [220, 330])


def make_replay_review(
    root: Path,
    *,
    frames: int = 960000,
    duck_db: float = -5.0,
    leak: str | None = None,
    change: str | None = None,
    with_trace: bool = True,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    f = np.arange(frames)
    phase = f[:, None] * (2 * np.pi / SAMPLE_RATE)
    fade = np.interp(f, [360000, 364800, 720000, 724800], [0, 1, 1, 0])
    gain = 10 ** (
        np.interp(f, [480000, 481680, 500640, 534720], [0, duck_db, duck_db, 0]) / 20
    )
    steps = np.zeros((frames, CHANNELS))
    for start in (0, 120000, 492000, 815000):
        t = phase[: len(steps[start : start + 9000])]
        steps[start : start + 9000] = 4500 * np.exp(-6 * t) * np.cos(t * [93, 94])
    layers = {
        "score": 3500 * (np.sin(phase * [165, 220]) + np.sin(phase * 277)),
        "pulse": pulse_stem(frames) * fade[:, None],
        "ambience": np.random.default_rng(17).normal(0, 150, steps.shape),
        "steps": steps,
        "gate": np.zeros_like(steps),
    }
    t = phase[: len(phase[480000:])]
    layers["gate"][480000:] = 5000 * np.exp(-t) * np.cos(t * [880, 1320])
    profiles = {}
    hashes: dict[str, dict[str, str]] = {}
    mixes = {}
    for profile in ("A", "B"):
        paths = {}
        hashes[profile] = {}
        mix = np.zeros_like(steps)
        for name, signal in layers.items():
            if profile == "B" and name in ("pulse", "score"):
                signal = signal * gain[:, None]
            if profile == "B" and name == "steps":
                if leak == "steps":
                    signal[1, 0] += 1
                if change == "steps_B":
                    signal[492000:493000] *= 0.8
            mix += signal
            paths[name] = f"{profile}_{name}.wav"
            hashes[profile][name] = write_wave(root / paths[name], np.rint(signal))
        if profile == "B" and leak == "mix_outside":
            mix[534720, 1] += 1
        mixes[profile] = mix
        profiles[profile] = {"mix": f"{profile}.wav", "layers": paths}
        write_wave(root / f"{profile}.wav", np.rint(mix))
    a, b = mixes.values()
    diff = np.rint(a) != np.rint(b)
    rows = np.flatnonzero(diff.any(axis=1))
    inside = (f >= 480000) & (f < 534720)
    common = {"version": 1, "sample_rate": SAMPLE_RATE, "frames": frames}
    metrics = {
        **common,
        "layer_sha256": hashes,
        "tails": "none",
        "max_outside_delta": float(np.max(np.abs(a[~inside] - b[~inside]))) / 32768,
        "unequal_inside": int(diff[inside].sum()),
        "unequal_outside": int(diff[~inside].sum()),
        "first_diff_frame": int(rows[0]) if rows.size else None,
        "last_diff_frame": int(rows[-1]) if rows.size else None,
        "gain": float(gain.min()),
        "peak": float(np.abs(a).max()) / 32768,
    }
    (root / "comparison.json").write_text(json.dumps(metrics))
    review = root / "review.json"
    review.write_text(
        json.dumps(
            {
                **common,
                "target": "replay",
                "profiles": profiles,
                "markers": [{"frame": 480000, "label": "gate"}],
                "metrics": "comparison.json",
            }
        )
    )
    if with_trace:
        decisions = [
            {
                "kind": "level",
                "value": value,
                "request_frame": request,
                "due_frame": due,
                "resolved_frame": due,
                "status": "applied",
                "fade_frames": 4800,
            }
            for value, request, due in [(1, 330240, 360000), (0, 700800, 720000)]
        ]
        (root / "traces").mkdir(exist_ok=True)
        (root / "traces/replay.json").write_text(
            json.dumps(
                {
                    **common,
                    "scene_id": "replay",
                    "seed": 17,
                    "decisions": decisions,
                    "plays": [],
                }
            )
        )
    return review
