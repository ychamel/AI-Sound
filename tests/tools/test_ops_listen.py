"""Tests for worker, audition and check operation handlers."""

from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

import tide.ops
from tide.common import TideError
from tide.ops.handlers import listen

WORKER_HINT = "start the worker: see docs/sources.md; CPU builds work without it"


def test_generate_submits_absolute_project_and_optional_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    seen: dict[str, Any] = {}

    def request(operation: str, params: dict[str, Any]) -> dict[str, Any]:
        seen["operation"] = operation
        seen["params"] = params
        return {"job_id": "job-1", "status": "queued"}

    monkeypatch.setattr(
        listen, "library", lambda name: SimpleNamespace(request=request)
    )

    envelope = tide.ops.invoke(
        "generate",
        {
            "project": "project",
            "kind": "music",
            "prompt": "glass bell",
            "seed": 7,
            "duration_s": 2.5,
            "tags": ["bell"],
            "conditioning_id": "source-1",
            "settings": {"quality": "draft"},
        },
    )

    assert envelope["ok"] is True
    assert envelope["result"] == {"job_id": "job-1", "status": "queued"}
    assert seen == {
        "operation": "submit",
        "params": {
            "project": str((tmp_path / "project").resolve()),
            "kind": "music",
            "prompt": "glass bell",
            "seed": 7,
            "duration_s": 2.5,
            "tags": ["bell"],
            "conditioning_id": "source-1",
            "settings": {"quality": "draft"},
        },
    }


def test_generate_maps_missing_worker_to_actionable_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(name: str) -> ModuleType:
        raise TideError("INTERNAL_ERROR", "tide.worker", "library is not installed")

    monkeypatch.setattr(listen, "library", missing)

    envelope = tide.ops.invoke(
        "generate",
        {
            "project": str(tmp_path),
            "kind": "music",
            "prompt": "bell",
            "seed": 1,
            "duration_s": 1.0,
        },
    )

    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "WORKER_UNAVAILABLE"
    assert envelope["error"]["hint"] == WORKER_HINT


def test_generate_normalizes_worker_offline_hint(fake_libs, tmp_path: Path) -> None:
    envelope = tide.ops.invoke(
        "generate",
        {
            "project": str(tmp_path),
            "kind": "ingredient",
            "prompt": "chime",
            "seed": 3,
            "duration_s": 1.0,
        },
    )

    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "WORKER_UNAVAILABLE"
    assert envelope["error"]["hint"] == WORKER_HINT


@pytest.mark.parametrize("action", ["status", "cancel"])
def test_job_forwards_action_and_id(
    action: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def request(operation: str, params: dict[str, Any]) -> dict[str, Any]:
        seen["operation"] = operation
        seen["params"] = params
        return {"job_id": params["job_id"], "status": action}

    monkeypatch.setattr(
        listen, "library", lambda name: SimpleNamespace(request=request)
    )

    envelope = tide.ops.invoke("job", {"job_id": "job-1", "action": action})

    assert envelope["ok"] is True
    assert envelope["result"] == {"job_id": "job-1", "status": action}
    assert seen == {"operation": action, "params": {"job_id": "job-1"}}


def test_job_passes_job_not_found_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def request(operation: str, params: dict[str, Any]) -> dict[str, Any]:
        raise TideError("JOB_NOT_FOUND", "/job_id", "job does not exist")

    monkeypatch.setattr(
        listen, "library", lambda name: SimpleNamespace(request=request)
    )

    envelope = tide.ops.invoke("job", {"job_id": "missing", "action": "status"})

    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "JOB_NOT_FOUND"


def test_audition_writes_artifacts_and_returns_serve_command(
    fake_libs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: dict[str, Any] = {}
    review_helpers = ModuleType("tide.review.diagnostics")
    notes_helpers = ModuleType("tide.review.notes")

    def write_diagnostics(review: Path, out_dir: Path | None = None) -> Path:
        calls["diagnostics"] = (review, out_dir)
        assert out_dir is not None
        return out_dir / "diagnostics" / "diagnostics.json"

    def ensure_notes(review: Path) -> Path:
        calls["notes"] = review
        return review.parent / "notes.json"

    review_helpers.write_diagnostics = write_diagnostics  # type: ignore[attr-defined]
    notes_helpers.ensure_notes = ensure_notes  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "tide.review.diagnostics", review_helpers)
    monkeypatch.setitem(sys.modules, "tide.review.notes", notes_helpers)

    envelope = tide.ops.invoke(
        "audition",
        {
            "bank": str(tmp_path / "bank.json"),
            "out": str(tmp_path / "out"),
            "trace": str(tmp_path / "trace.json"),
        },
    )

    review = tmp_path / "out" / "review" / "review.json"
    assert envelope["ok"] is True
    assert envelope["result"] == {
        "review": str(review),
        "metrics": str(review.parent / "comparison.json"),
        "diagnostics": str(tmp_path / "out" / "diagnostics" / "diagnostics.json"),
        "notes": str(review.parent / "notes.json"),
        "serve_command": f"python -m tide serve --review {review}",
    }
    assert calls == {
        "diagnostics": (review, tmp_path / "out"),
        "notes": review,
    }


def test_check_uses_existing_review_and_verifies_export(
    fake_libs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tide.review import checks

    out = tmp_path / "out"
    review = out / "review" / "review.json"
    review.parent.mkdir(parents=True)
    review.write_text("{}", encoding="utf-8")
    calls: dict[str, Any] = {}

    def run_checks(
        bank: Path,
        out: Path,
        *,
        review: Path | None,
        engine: Path | None,
        game_bank: Path | None = None,
    ) -> dict[str, Any]:
        calls.update(
            bank=bank, out=out, review=review, engine=engine, game_bank=game_bank
        )
        return {
            "passed": True,
            "report": out / "report.json",
            "diagnostics": [],
            "issues": [],
        }

    monkeypatch.setattr(checks, "run_checks", run_checks)

    envelope = tide.ops.invoke(
        "check",
        {"bank": str(tmp_path / "bank.json"), "out": str(out), "use": "game"},
    )

    assert envelope["ok"] is True
    assert envelope["result"]["release"] == {"valid": True, "assets": 1, "use": "game"}
    assert envelope["result"]["passed"] is True
    assert calls == {
        "bank": tmp_path / "bank.json",
        "out": out,
        "review": review,
        "engine": None,
        "game_bank": None,
    }


def test_check_failure_becomes_check_failed_with_report_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tide.review import checks

    report = tmp_path / "out" / "report.json"

    def run_checks(
        bank: Path,
        out: Path,
        *,
        review: Path | None,
        engine: Path | None,
        game_bank: Path | None = None,
    ) -> dict[str, Any]:
        report.parent.mkdir(parents=True)
        report.write_text("{}", encoding="utf-8")
        return {
            "passed": False,
            "report": report,
            "diagnostics": [],
            "issues": [{"message": "peak is over limit"}],
        }

    monkeypatch.setattr(checks, "run_checks", run_checks)

    envelope = tide.ops.invoke(
        "check", {"bank": str(tmp_path / "bank.json"), "out": str(tmp_path / "out")}
    )

    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "CHECK_FAILED"
    assert envelope["error"]["path"] == str(report)
    assert envelope["error"]["message"] == "1 measured issue(s): peak is over limit"
    assert report.is_file()
