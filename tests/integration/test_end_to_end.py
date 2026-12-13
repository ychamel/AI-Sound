"""Real end-to-end release run: authored Tide Gate project to curated deliverables.

Runs the acceptance runner against the real CLI (no fakes), then the report and
curation scripts, and checks the evidence rows and the curated manifest. Godot,
GPU and AC4 rows are OPEN or covered elsewhere: they are asserted only when their
prerequisites exist.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tide.common import sha256_file

ROOT = Path(__file__).resolve().parents[2]
PROJECT = ROOT / "examples/tide_gate"
OFFLINE_STEPS = (
    "health",
    "validate",
    "build_cue",
    "build_family",
    "build_scene",
    "audition",
    "export_game",
    "export_pack",
    "check",
    "rights_demo",
    "parity",
    "worker_offline",
)

pytestmark = pytest.mark.integration


def _run(*argv: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *argv],
        cwd=ROOT,
        env=dict(os.environ),
        capture_output=True,
        text=True,
        check=False,
        timeout=900,
    )


@pytest.fixture(scope="module")
def evidence(tmp_path_factory: pytest.TempPathFactory) -> dict:
    if not (ROOT / "tide/__main__.py").is_file() or not PROJECT.is_dir():
        pytest.skip("tide CLI or the Tide Gate project is not merged")
    out = tmp_path_factory.mktemp("evidence")
    result = _run(
        "scripts/integrate.py",
        "--project",
        str(PROJECT),
        "--out",
        str(out),
        "--only",
        *OFFLINE_STEPS,
    )
    assert result.stdout, result.stderr
    document = json.loads(result.stdout.splitlines()[-1])
    document["out"] = str(out)
    return document


def test_offline_acceptance_steps_are_verified(evidence: dict) -> None:
    rows = {row["id"]: row for row in evidence["steps"]}
    assert set(OFFLINE_STEPS) <= set(rows)
    failing = {
        name: rows[name].get("reason")
        for name in OFFLINE_STEPS
        if rows[name]["status"] != "verified"
    }
    assert not failing


def test_report_and_curation_ship_only_verified_files(
    evidence: dict, tmp_path: Path
) -> None:
    evidence_json = Path(evidence["out"]) / "evidence.json"
    report = tmp_path / "report.md"
    deliverables = tmp_path / "deliverables"
    for script, flag, target in (
        ("scripts/report.py", "--out", report),
        ("scripts/curate.py", "--out", deliverables),
    ):
        result = _run(script, "--evidence", str(evidence_json), flag, str(target))
        assert result.returncode == 0, result.stderr or result.stdout

    text = report.read_text(encoding="utf-8")
    assert "OPEN" in text  # gpu and music rows are reported, never silently passed
    manifest = json.loads((deliverables / "MANIFEST.json").read_text("utf-8"))
    assert manifest["files"]
    for use in ("game", "pack"):
        assert (deliverables / f"exports/{use}/rights.json").is_file()
    for rel, digest in manifest["files"].items():
        assert sha256_file(deliverables / rel) == digest, rel
