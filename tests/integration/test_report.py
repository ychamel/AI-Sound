"""Report and deliverable curation tests using the fake integration runner."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from scripts.curate import curate
from scripts.curate import main as curate_main
from scripts.evidence.hashes import verify_tree
from scripts.report import render_report, write_report
from tests.release.bankfx import BankBuilder, rights
from tide.release import export_bank

ROOT = Path(__file__).resolve().parents[2]
FAKE = shlex.join(
    [sys.executable, str(Path(__file__).with_name("fake_tide.py").resolve())]
)
LAUNCH = """import runpy, sys
from tests.integration import fake_tide
sys.modules['tide.ops'] = fake_tide
runpy.run_path('scripts/integrate.py', run_name='__main__')
"""


def _fake_evidence(tmp_path: Path) -> Path:
    git = shutil.which("git")
    assert git
    (tmp_path / "git").symlink_to(git)
    out = tmp_path / "build" / "evidence"
    env = dict(
        os.environ,
        PATH=str(tmp_path),
        FAKE_MODE="broken",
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
            "--godot-command",
            FAKE + " godot --bank {bank} --out {out}",
        ],
        cwd=ROOT,
        check=False,
        env=env,
        text=True,
        capture_output=True,
        timeout=120,
    )
    assert result.stdout, result.stderr
    assert result.returncode == 1, result.stdout
    evidence_path = out / "evidence.json"
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert json.loads(result.stdout) == evidence
    statuses = {row["status"] for row in evidence["steps"]}
    assert statuses == {"verified", "failed", "OPEN"}
    return evidence_path


def test_report_is_deterministic_and_lists_open_first(tmp_path: Path) -> None:
    evidence_path = _fake_evidence(tmp_path)
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    report_path = tmp_path / "docs" / "report.md"
    report_path.parent.mkdir(parents=True)
    report_path.write_text(
        "# Release evidence report\n\n"
        "<!-- BEGIN GENERATED REPORT -->\nold\n<!-- END GENERATED REPORT -->\n",
        encoding="utf-8",
    )

    body = render_report(evidence, evidence_path.parent)
    write_report(report_path, body)
    first = report_path.read_bytes()
    write_report(report_path, body)
    second = report_path.read_bytes()
    assert first == second

    report = first.decode("utf-8")
    assert "<!-- BEGIN GENERATED REPORT -->" in report
    assert "<!-- END GENERATED REPORT -->" in report
    assert "## OPEN items" in report
    assert "## Measurements vs listening judgments" in report
    assert "No listener or critique notes are present in the evidence." in report
    assert "## Known limitations" in report
    assert "Dummy driver labelling" in report
    assert "Git head" in report and "Exact command" in report
    assert "build_scene" in report and "run-" in report
    assert "2026-12-" not in report

    table = report.split("## Acceptance criteria\n\n", 1)[1]
    criterion_order = [
        line.split("|", 2)[1].strip()
        for line in table.splitlines()
        if line.startswith("| AC")
    ]
    assert criterion_order[:3] == ["AC3", "AC4", "AC7"]
    assert criterion_order.index("AC6") > criterion_order.index("AC7")
    assert "| AC6 | failed |" in table
    assert "| AC3 | OPEN |" in table


def _relative(root: Path, path: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _add_step(
    steps: list[dict[str, Any]],
    *,
    step_id: str,
    ac: str,
    target: str | None,
    artifacts: list[str],
) -> None:
    row: dict[str, Any] = {
        "id": step_id,
        "ac": ac,
        "command": f"python -m tide build --target {target}"
        if target
        else "python -m tide health",
        "status": "verified",
        "observed": {"frames": 4800, "sample_rate": 48000},
        "artifacts": artifacts,
        "deliverable": True,
    }
    if target:
        row["target"] = target
    steps.append(row)


def _curation_fixture(
    tmp_path: Path, *, missing_layer: bool = False, large_diagnostic: bool = False
) -> tuple[Path, Path, dict[str, str]]:
    evidence_root = tmp_path / "build" / "evidence"
    bank_root = evidence_root / "run" / "review" / "bank"
    builder = BankBuilder(bank_root)
    gate = builder.asset("gate")
    step = builder.asset("step")
    game_only = builder.asset("game-only", rights_=rights(pack="deny"))
    unknown = builder.asset("unknown", rights_=rights(game="unknown", pack="unknown"))
    builder.cue("gate_chime", gate)
    builder.cue("step_ok", step)
    builder.cue("step_game_only", game_only)
    builder.cue("step_unknown", unknown)
    builder.event("footstep", ["step_game_only"])
    builder.event("unknown_event", ["step_unknown"])
    builder.event("safe_event", ["step_ok"])
    builder.scene("replay", [("safe_event", step)])
    bank_path = builder.write()

    bank_artifacts = [_relative(evidence_root, bank_path)]
    bank_artifacts.extend(
        _relative(evidence_root, bank_root / asset["path"])
        for asset in builder.bank["assets"].values()
    )
    bank_artifacts.extend(
        _relative(evidence_root, bank_root / scene["trace"])
        for scene in builder.bank["scenes"].values()
    )

    steps: list[dict[str, Any]] = []
    _add_step(
        steps,
        step_id="build_cue",
        ac="AC1",
        target="cue:gate_chime",
        artifacts=bank_artifacts,
    )
    _add_step(
        steps,
        step_id="render_game_only",
        ac="AC1",
        target="cue:step_game_only",
        artifacts=bank_artifacts,
    )
    _add_step(
        steps,
        step_id="build_family",
        ac="AC1",
        target="event:footstep",
        artifacts=bank_artifacts,
    )
    _add_step(
        steps,
        step_id="render_unknown",
        ac="AC1",
        target="event:unknown_event",
        artifacts=bank_artifacts,
    )
    _add_step(
        steps,
        step_id="build_scene",
        ac="AC1",
        target="scene:replay",
        artifacts=bank_artifacts,
    )

    page = evidence_root / "run" / "review" / "review"
    page.mkdir(parents=True)
    profile_docs: dict[str, dict[str, Any]] = {}
    page_files = []
    for profile in ("A", "B"):
        mix = f"{profile}_mix.wav"
        gate_layer = f"{profile}_gate.wav"
        step_layer = f"{profile}_steps.wav"
        (page / mix).write_bytes(
            (bank_root / builder.bank["assets"][step]["path"]).read_bytes()
        )
        (page / gate_layer).write_bytes(
            (bank_root / builder.bank["assets"][gate]["path"]).read_bytes()
        )
        if not (missing_layer and profile == "B"):
            (page / step_layer).write_bytes(
                (bank_root / builder.bank["assets"][step]["path"]).read_bytes()
            )
        profile_docs[profile] = {
            "mix": mix,
            "layers": {"gate": gate_layer, "steps": step_layer},
        }
        page_files.extend([mix, gate_layer, step_layer])

    (page / "comparison.json").write_text('{"version":1}\n', encoding="utf-8")
    (page / "index.html").write_text("<main>review</main>\n", encoding="utf-8")
    (page / "notes.json").write_text(
        json.dumps(
            {
                "version": 1,
                "notes": [
                    {
                        "frame": 2400,
                        "profile": "A",
                        "layer": "steps",
                        "text": "Transient is clear.",
                        "author": "listener",
                        "kind": "listener",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    review = {
        "version": 1,
        "target": "scene:replay",
        "sample_rate": 48000,
        "frames": 4800,
        "profiles": profile_docs,
        "metrics": "comparison.json",
    }
    (page / "review.json").write_text(
        json.dumps(review, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    page_files.extend(["comparison.json", "index.html", "notes.json", "review.json"])
    page_artifacts = [
        _relative(evidence_root, page / relative)
        for relative in [
            *page_files,
            "comparison.json",
            "index.html",
            "notes.json",
            "review.json",
        ]
    ]
    _add_step(
        steps,
        step_id="audition",
        ac="AC6",
        target="scene:replay",
        artifacts=page_artifacts,
    )

    export_bank_root = evidence_root / "run" / "export_review" / "bank"
    export_builder = BankBuilder(export_bank_root)
    export_asset = export_builder.asset("export-safe")
    export_builder.cue("gate_chime", export_asset)
    export_builder.event("safe_event", ["gate_chime"])
    export_builder.scene("replay", [("safe_event", export_asset)])
    export_bank_path = export_builder.write()

    exports_root = evidence_root / "run" / "exports"
    for use in ("game", "pack"):
        result = export_bank(export_bank_path, exports_root, use)
        exported_bank = Path(result["bank"])
        _add_step(
            steps,
            step_id=f"export_{use}",
            ac="AC7",
            target="scene:replay",
            artifacts=[
                _relative(evidence_root, exported_bank),
                _relative(evidence_root, exported_bank.with_name("rights.json")),
                _relative(evidence_root, exported_bank.with_name("provenance.json")),
            ],
        )

    diagnostics = evidence_root / "run" / "checks" / "diagnostics"
    diagnostics.mkdir(parents=True)
    (diagnostics / "peaks.json").write_text('{"peak_dbfs":-1.0}\n', encoding="utf-8")
    (diagnostics / "spectrum.png").write_bytes(b"fixture png")
    diagnostic_paths = [diagnostics / "peaks.json", diagnostics / "spectrum.png"]
    if large_diagnostic:
        large = diagnostics / "large-diagnostic.json"
        with large.open("wb") as stream:
            stream.seek(100_000_000)
            stream.write(b"x")
        diagnostic_paths.append(large)
    _add_step(
        steps,
        step_id="diagnostics",
        ac="AC3",
        target="scene:replay",
        artifacts=[_relative(evidence_root, path) for path in diagnostic_paths],
    )

    evidence = {
        "version": 1,
        "git_head": "0123456789abcdef0123456789abcdef01234567",
        "command": "python scripts/integrate.py --project fixture",
        "steps": steps,
        "open": [],
    }
    evidence_root.mkdir(parents=True, exist_ok=True)
    evidence_path = evidence_root / "evidence.json"
    evidence_path.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    docs = tmp_path / "docs"
    docs.mkdir(parents=True)
    (docs / "report.md").write_text(
        "# Release evidence report\n\n"
        "<!-- BEGIN GENERATED REPORT -->\ninitial\n<!-- END GENERATED REPORT -->\n",
        encoding="utf-8",
    )
    return (
        evidence_path,
        tmp_path / "deliverables",
        {
            "game_only": game_only,
            "unknown": unknown,
            "gate": gate,
        },
    )


def _verify_manifest_payload(output: Path, tmp_path: Path) -> None:
    manifest_path = output / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["version"] == 1
    assert manifest["files"] == dict(sorted(manifest["files"].items()))
    payload = tmp_path / "manifest-payload"
    for path in output.rglob("*"):
        if path.is_file() and path.name != "MANIFEST.json":
            destination = payload / path.relative_to(output)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
    assert verify_tree(payload, manifest_path)["status"] == "verified"


def test_curate_suppresses_noncleared_renders_and_copies_complete_page(
    tmp_path: Path,
) -> None:
    evidence_path, output, ids = _curation_fixture(tmp_path)
    output.mkdir()
    (output / "stale.txt").write_text("remove me", encoding="utf-8")
    (output / "old").mkdir()
    (output / "old" / "stale.json").write_text("{}", encoding="utf-8")

    result = curate(evidence_path, output)
    assert result["warning"] is False
    assert (output / "gate_chime.wav").is_file()
    assert not (output / "footstep").exists()
    assert not (output / "stale.txt").exists()
    assert not (output / "old").exists()
    assert (output / "review" / "review.json").is_file()
    assert (output / "review" / "A_steps.wav").is_file()
    assert (output / "review" / "B_steps.wav").is_file()
    assert (output / "A.mix.wav").is_file()
    assert (output / "B.mix.wav").is_file()
    assert (output / "diagnostics" / "diagnostics" / "peaks.json").is_file()
    assert not (output / "review" / "notes.json").exists()
    assert "Transient is clear." in (output / "report.md").read_text(encoding="utf-8")
    assert (output / "exports" / "game" / "rights.json").is_file()
    assert (output / "exports" / "pack" / "provenance.json").is_file()

    suppressed = json.loads((output / "SUPPRESSED.json").read_text(encoding="utf-8"))
    blocked = {
        asset_id
        for item in suppressed["suppressed"]
        for asset_id in item["blocking_asset_ids"]
    }
    assert ids["game_only"] in blocked
    assert ids["unknown"] in blocked
    report = (output / "report.md").read_text(encoding="utf-8")
    assert ids["game_only"] in report
    assert ids["unknown"] in report
    _verify_manifest_payload(output, tmp_path)


def test_incomplete_review_page_is_omitted_as_a_unit(tmp_path: Path) -> None:
    evidence_path, output, _ = _curation_fixture(tmp_path, missing_layer=True)
    result = curate(evidence_path, output)
    assert result["warning"] is False
    assert not (output / "review").exists()
    assert (output / "A.mix.wav").is_file()
    assert (output / "B.mix.wav").is_file()
    suppressed = json.loads((output / "SUPPRESSED.json").read_text(encoding="utf-8"))
    assert any(
        any("review page omitted" in reason for reason in item["reasons"])
        for item in suppressed["suppressed"]
    )
    assert "review page omitted" in (output / "report.md").read_text(encoding="utf-8")


def test_size_over_100_mb_is_reported_without_refusal(tmp_path: Path) -> None:
    evidence_path, output, _ = _curation_fixture(tmp_path, large_diagnostic=True)
    result = curate(evidence_path, output)
    assert result["warning"] is True
    assert result["size_bytes"] > 100_000_000
    report = (output / "report.md").read_text(encoding="utf-8")
    assert "Warning" in report
    assert "size is report-only" in report
    assert (output / "MANIFEST.json").is_file()


def test_missing_required_listed_render_exits_two(tmp_path: Path) -> None:
    evidence_path, output, _ = _curation_fixture(tmp_path)
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    cue_row = next(row for row in evidence["steps"] if row["id"] == "build_cue")
    wav = next(path for path in cue_row["artifacts"] if path.endswith(".wav"))
    (evidence_path.parent / wav).unlink()
    assert curate_main(["--evidence", str(evidence_path), "--out", str(output)]) == 2
