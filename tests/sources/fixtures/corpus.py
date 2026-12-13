"""Deterministic retrieval fixtures and shared scoring for CPU and CLAP runs."""

import json
from pathlib import Path
from typing import Literal

import numpy as np
from scipy.signal import butter, sosfilt

from tide.common import SAMPLE_RATE, write_wav
from tide.store import ingest, search

# Captions describe the synthesis independently of the retrieval wording.
CAPTIONS = {
    "bell": "bright ringing metal bell",
    "sea": "low rolling ocean noise",
    "step": "damp step with a short splash",
    "wood": "hollow knock on timber",
    "steam": "steady high pressure air hiss",
    "kick": "deep bass percussion hit",
    "rise": "ascending electronic tone",
    "fall": "descending pure tone",
    "alert": "repeated warning beeps",
    "buzz": "electrical mains hum with harmonics",
    "air": "soft rushing gust of air",
    "tick": "regular short clock clicks",
}


def queries() -> list[dict]:
    return json.loads(
        Path(__file__).with_name("queries.json").read_text(encoding="utf-8")
    )


def _sounds(index: int) -> dict[str, np.ndarray]:
    t = np.arange(2 * SAMPLE_RATE) / SAMPLE_RATE
    time = t * (1 + 0.03 * index)
    phase = 2 * np.pi * time
    noise = np.random.default_rng(index).standard_normal(t.size)

    def filtered(freq: float, mode: Literal["lowpass", "highpass"]) -> np.ndarray:
        return sosfilt(butter(3, freq, mode, fs=SAMPLE_RATE, output="sos"), noise)

    return {
        "bell": (np.sin(1800 * phase) + 0.4 * np.sin(3740 * phase)) * np.exp(-4 * time),
        "sea": filtered(110, "lowpass") * (0.6 + 0.3 * np.sin(phase)),
        "step": np.sin(120 * phase) * np.exp(-22 * time)
        + noise * time * 8 * np.exp(-10 * time),
        "wood": (np.sin(480 * phase) + np.sin(735 * phase)) * np.exp(-32 * time),
        "steam": filtered(5500, "highpass"),
        "kick": np.sin(phase * 58 - 12 * np.exp(-35 * time)) * np.exp(-8 * time),
        "rise": np.sin(phase * (250 + 600 * t)),
        "fall": np.sin(phase * (2700 - 550 * t)),
        "alert": np.sin(930 * phase) * (time % 0.4 < 0.18),
        "buzz": np.tanh(6 * np.sin(60 * phase)),
        "air": filtered(800, "lowpass") * np.sin(np.pi * t / 2) ** 3,
        "tick": noise * np.exp(-300 * (time % 0.5)),
    }


def build(project: Path, *, sparse: bool) -> dict[str, str]:
    """Both indexes contain identical masters. Sparse keeps one tagged candidate per family."""
    project.mkdir(parents=True)
    ids = {}
    tags = {q["example"][:-1]: q["tag"] for q in queries()}
    for index in range(4):
        for family, audio in _sounds(index).items():
            name = f"{family}{index}"
            audio *= 0.7 / np.max(np.abs(audio))
            master = project / "input.wav"
            write_wav(master, np.column_stack((audio, audio)))
            prompt = CAPTIONS[family]
            metadata = {
                "tags": []
                if sparse and index != 1
                else sorted({tags[family], *prompt.split()}),
                "pitch_hz": None,
                "parents": [],
                "provenance": {
                    "kind": "synthesis",
                    "origin": "procedural fixture",
                    "prompt": prompt,
                    "settings": {"variant": index},
                    "tools": {"corpus": "1"},
                    "input_hashes": [],
                    "rights": {
                        "holder": "Tide tests",
                        "license": "original work",
                        "game": "unknown",
                        "pack": "unknown",
                        "attribution": "",
                        "evidence": ["tests/sources/fixtures/corpus.py"],
                    },
                },
            }
            ids[name] = ingest(project, master, metadata)["source_id"]
    master.unlink()
    return ids


def baseline(project: Path, ids: dict[str, str]) -> dict[str, list[list[str]]]:
    names = {value: key for key, value in ids.items()}
    rankings: dict[str, list[list[str]]] = {"text": [], "tags": [], "descriptor": []}
    for q in queries():
        example = ids[q["example"]]
        options: dict[str, dict] = {
            "text": {"query": q["text"]},
            "tags": {"tags": [q["tag"]]},
            "descriptor": {"like": example},
        }
        for mode, args in options.items():
            hits = search(project, limit=len(ids), **args)
            rankings[mode].append(
                [names[h["source_id"]] for h in hits if h["source_id"] != example]
            )
    return rankings


def score(rankings: list[list[str]]) -> dict[str, float]:
    """Missing results count as misses, including short top threes."""
    precision, reciprocal = [], []
    for q, ranked in zip(queries(), rankings, strict=True):
        ranks = [i for i, name in enumerate(ranked, 1) if name in q["relevant"]]
        precision.append(sum(i <= 3 for i in ranks) / 3)
        reciprocal.append(1 / ranks[0] if ranks else 0)
    return {"P@3": float(np.mean(precision)), "MRR": float(np.mean(reciprocal))}
