"""Opt-in real generation on the local GPU. Skips with a precise blocker record; never fakes success.

Rerun: TIDE_REAL_GPU=1 python -m pytest tests/sources/test_real_generation.py -s
Evidence is written to build/sources/real_generation.json.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tide.worker.probe import device_probe

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "build" / "sources" / "real_generation.json"
RERUN = "TIDE_REAL_GPU=1 inference/evaluate/real_acceptance.sh --model <model-id>"


def test_explicit_sfx_model_can_be_measured_without_music(tmp_path, monkeypatch):
    from tide_inference.evaluate_real import _models

    model = "stable-audio-3-small-sfx-base"
    monkeypatch.setenv("TIDE_REAL_MODELS", model)
    plan = _models(tmp_path)
    assert {kind: entry.model_id for kind, entry in plan.items()} == {
        "ingredient": model,
        "texture": model,
    }


def test_real_generation_on_gpu():
    gpu = device_probe()
    if os.environ.get("TIDE_REAL_GPU") != "1" or not gpu["available"]:
        blocker = {
            "status": "OPEN",
            "criterion": "AC3 real local generation",
            "gpu": gpu,
            "rerun": RERUN,
            "opt_in": os.environ.get("TIDE_REAL_GPU") == "1",
        }
        EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
        EVIDENCE.write_text(json.dumps(blocker, indent=1, sort_keys=True) + "\n")
        reason = gpu["reason"] if not gpu["available"] else "set TIDE_REAL_GPU=1 to run"
        pytest.skip(
            f"OPEN: {reason}; next action: {gpu['next_action'] or 'n/a'}; rerun: {RERUN}"
        )
    from tide_inference.evaluate_real import (
        run_real_acceptance,  # implemented by the evaluation task
    )

    evidence = run_real_acceptance(EVIDENCE)
    assert evidence["status"] in ("VERIFIED", "MEASURED"), (
        evidence
    )  # VERIFIED additionally needs listening notes and rights evidence
    for kind in ("ingredient", "texture", "music"):
        take = evidence["takes"][kind]
        assert take["cold"]["inference_s"] > 0 and take["warm"]["inference_s"] > 0
        assert take["peak_vram_mb"] > 0 and take["reopened_after_shutdown"] is True
