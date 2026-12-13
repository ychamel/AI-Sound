"""Test-only stand-ins for the C, S and R libraries, installed into `sys.modules`.

Shapes follow shared/design/interfaces/python.v1.md. They exist so T's adapters and handlers are
tested before (and independently of) the real libraries; shipped code never imports this module.
"""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any

from tide.common import TideError


def _require_project(project: Path) -> None:
    if not (Path(project) / "palette.json").is_file():
        raise TideError(
            "MISSING_SOURCE",
            str(Path(project) / "palette.json"),
            "no palette.json",
            "Pass the project directory that contains palette.json.",
        )


def _core() -> types.ModuleType:
    mod = types.ModuleType("tide.core")

    def validate(project: Path, target: str | None = None) -> dict[str, Any]:
        _require_project(project)
        return {"valid": True, "documents": 3}

    def build(
        project: Path, out: Path, target: str, pin: str | None = None
    ) -> dict[str, Any]:
        _require_project(project)
        bank = Path(out) / "bank" / "bank.json"
        bank.parent.mkdir(parents=True, exist_ok=True)
        bank.write_text(json.dumps({"version": 1, "target": target}), encoding="utf-8")
        build_json = Path(out) / "build.json"
        build_json.write_text("{}", encoding="utf-8")
        return {
            "target": target,
            "bank": str(bank),
            "build": str(build_json),
            "cache": {"hits": 0, "misses": 1},
            "affected_events": [],
        }

    def compare(bank: Path, out: Path, trace: Path | None = None) -> dict[str, Any]:
        review = Path(out) / "review" / "review.json"
        review.parent.mkdir(parents=True, exist_ok=True)
        review.write_text("{}", encoding="utf-8")
        return {
            "review": str(review),
            "metrics": str(review.parent / "comparison.json"),
        }

    def revision(
        project: Path, out: Path, action: str, name: str, items: list[str] | None = None
    ) -> dict[str, Any]:
        if action in ("keep", "restore") and not items:
            raise TideError(
                "INVALID_INPUT",
                "/items",
                f"{action} needs explicit items",
                "Pass --items.",
            )
        manifest = Path(out) / "revisions" / f"{name}.json"
        return {
            "name": name,
            "manifest": str(manifest),
            "affected_events": [],
            "changes": [],
        }

    mod.validate, mod.build, mod.compare, mod.revision = (
        validate,
        build,
        compare,
        revision,
    )
    return mod


def _store() -> types.ModuleType:
    mod = types.ModuleType("tide.store")
    records: list[dict[str, Any]] = []

    def ingest(project: Path, path: Path, metadata: dict[str, Any]) -> dict[str, Any]:
        if not Path(path).is_file():
            raise TideError(
                "MISSING_SOURCE", str(path), "source file not found", "Check the path."
            )
        record = {
            "version": 1,
            "source_id": "a" * 64,
            "tags": metadata.get("tags", []),
            "duration_s": 1.0,
            "pitch_hz": metadata.get("pitch_hz"),
            "provenance": metadata.get("provenance", {}),
        }
        records.append(record)
        return record

    def search(
        project: Path, query: str = "", tags: list[str] | None = None, limit: int = 10
    ) -> list[dict[str, Any]]:
        return [r for r in records if not tags or set(tags) <= set(r["tags"])][:limit]

    mod.ingest, mod.search = ingest, search
    return mod


def _worker() -> types.ModuleType:
    mod = types.ModuleType("tide.worker")

    def probe() -> dict[str, Any]:
        return {
            "available": False,
            "reason": "worker not running",
            "device": None,
            "total_vram_mb": None,
            "free_vram_mb": None,
            "model": None,
            "revision": None,
            "warm": None,
            "queue_depth": None,
        }

    def request(op: str, params: dict[str, Any]) -> dict[str, Any]:
        raise TideError(
            "WORKER_UNAVAILABLE",
            "$TIDE_WORKER_SOCKET",
            "worker socket not found",
            "Start the worker (docs/sources.md); CPU builds work without it.",
        )

    mod.probe, mod.request = probe, request
    return mod


def _release() -> types.ModuleType:
    mod = types.ModuleType("tide.release")

    def export_bank(bank: Path, out: Path, use: str) -> dict[str, Any]:
        root = Path(out) / "exports" / use
        root.mkdir(parents=True, exist_ok=True)
        (root / "bank.json").write_text("{}", encoding="utf-8")
        (root / "rights.json").write_text("{}", encoding="utf-8")
        return {
            "bank": str(root / "bank.json"),
            "report": str(root / "rights.json"),
            "included": 1,
            "excluded": 0,
            "affected_events": [],
        }

    def verify_export(bank: Path, use: str) -> dict[str, Any]:
        return {"valid": True, "assets": 1, "use": use}

    mod.export_bank, mod.verify_export = export_bank, verify_export
    return mod


def install() -> None:
    """Replace the four libraries in `sys.modules` (and on the `tide` package) with fakes."""
    import tide

    for name, mod in (
        ("core", _core()),
        ("store", _store()),
        ("worker", _worker()),
        ("release", _release()),
    ):
        sys.modules[f"tide.{name}"] = mod
        setattr(tide, name, mod)
