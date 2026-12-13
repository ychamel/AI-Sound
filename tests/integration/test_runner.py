"""End-to-end acceptance runner tests against a real stdio subprocess."""

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
FAKE = shlex.join(
    [sys.executable, str(Path(__file__).with_name("fake_tide.py").resolve())]
)
# Substitute only the upstream Python catalog. Both transports remain separate processes.
LAUNCH = """import runpy, sys
from tests.integration import fake_tide
sys.modules['tide.ops'] = fake_tide
runpy.run_path('scripts/integrate.py', run_name='__main__')
"""


def _run(tmp_path: Path, mode: str, *args: str, exit_code: int = 0) -> dict[str, Any]:
    out = tmp_path / "evidence run"
    git = shutil.which("git")
    assert git
    (tmp_path / "git").symlink_to(git)
    env = dict(
        os.environ,
        PATH=str(tmp_path),
        FAKE_MODE=mode,
        TIDE_WORKER_SOCKET="fixture.sock",
    )
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            LAUNCH,
            "--project",
            str(tmp_path),
            "--out",
            str(out),
            "--cli",
            FAKE,
            *args,
        ],
        cwd=ROOT,
        check=False,
        env=env,
        text=True,
        capture_output=True,
        timeout=120,
    )
    assert result.stdout, result.stderr
    evidence = json.loads((out / "evidence.json").read_text())
    assert json.loads(result.stdout) == evidence
    steps = {row["id"]: row for row in evidence["steps"]}
    assert result.returncode == exit_code, {
        k: r.get("reason") for k, r in steps.items()
    }
    assert evidence["version"] == 1 and len(evidence["git_head"]) == 40
    assert evidence["open"] == [
        name for name, row in steps.items() if row["status"] == "OPEN"
    ]
    for name, row in steps.items():
        assert row["ac"].startswith("AC")
        assert row["seconds"] >= 0 and isinstance(row["observed"], dict)
        assert isinstance(row["command"], str)
        assert row["status"] in ("verified", "failed", "OPEN")
        if row["status"] != "verified":
            assert row["reason"]
        assert (out / "logs" / f"{name}.log").exists()
        for artifact in row["artifacts"]:
            assert not Path(artifact).is_absolute() and (
                out / artifact
            ).resolve().is_relative_to(out)
            assert (out / artifact).is_file()
    return steps


def test_full_flow(tmp_path: Path) -> None:
    rows = _run(
        tmp_path,
        "generation",
        "--godot-command",
        FAKE + " godot --bank {bank} --out {out}",
    )
    assert rows.pop("music")["status"] == "verified"
    assert set(rows) == {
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
        "godot",
        "gpu",
    }
    assert all(row["status"] == "verified" for row in rows.values()), {
        k: r.get("reason") for k, r in rows.items()
    }
    assert rows["worker_offline"]["observed"]["matching_banks"] == 4
    assert set(rows["check"]["observed"]) == {"game", "pack", "review"}
    assert rows["parity"]["observed"]["warm"] == [{"hits": 1, "misses": 0}] * 2
    assert rows["parity"]["observed"]["cold"] == [{"hits": 0, "misses": 1}] * 2
    assert rows["validate"]["observed"]["bad_input"]["path"] == "/project"
    assert (
        "fixture rejection" in (tmp_path / "evidence run/logs/validate.log").read_text()
    )
    for name in (
        "build_cue",
        "build_family",
        "build_scene",
        "audition",
        "check",
        "export_game",
        "export_pack",
    ):
        assert rows[name]["deliverable"] and rows[name]["target"]


def test_broken_review_continues_independent_steps(tmp_path: Path) -> None:
    rows = _run(tmp_path, "broken", "--only", "check", "godot", "gpu", exit_code=1)
    assert rows["audition"]["status"] == "failed"
    assert rows["audition"]["observed"]["ac6"]["status"] == "failed"
    assert rows["check"]["reason"] == "blocked by audition"
    assert rows["export_game"]["status"] == rows["export_pack"]["status"] == "verified"
    assert rows["godot"]["status"] == rows["gpu"]["status"] == "OPEN"


def test_failed_build_blocks_dependents(tmp_path: Path) -> None:
    rows = _run(
        tmp_path, "failed", "--only", "check", "rights_demo", "gpu", exit_code=1
    )
    assert rows["build_scene"]["status"] == "failed"
    for name in ("audition", "export_game", "export_pack", "rights_demo"):
        assert rows[name]["status"] == "OPEN"
        assert rows[name]["reason"] == "blocked by build_scene"
    assert rows["check"]["status"] == "OPEN"
    assert rows["gpu"]["reason"] == "service stopped"


@pytest.mark.parametrize("mode", ["schema", "mismatch", "cache"])
def test_parity_rejects_drift(tmp_path: Path, mode: str) -> None:
    rows = _run(tmp_path, mode, "--only", "parity", exit_code=1)
    assert rows["parity"]["status"] == "failed"
    assert "MCP" in rows["parity"]["reason"]


def test_offline_asset_drift_and_appended_godot_args(tmp_path: Path) -> None:
    rows = _run(
        tmp_path,
        "drift",
        "--only",
        "worker_offline",
        "godot",
        "--godot-command",
        FAKE + " godot",
        exit_code=1,
    )
    assert rows["worker_offline"]["status"] == "failed"
    assert "offline assets differ" in rows["worker_offline"]["reason"]
    assert rows["godot"]["status"] == "verified"
