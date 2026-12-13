"""Verify exact file manifests and bank asset/trace hashes."""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
from typing import Any

from tide.common import sha256_file

Doc = dict[str, Any]


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _add(
    checks: list[Doc], name: str, observed: object, expected: object, ok: bool
) -> None:
    checks.append(
        {"name": name, "observed": observed, "expected": expected, "ok": bool(ok)}
    )


def _valid_relative_path(value: object) -> bool:
    if not isinstance(value, str) or not value or "\\" in value:
        return False
    path = PurePosixPath(value)
    return (
        not path.is_absolute()
        and value not in {".", ".."}
        and ".." not in path.parts
        and all(part not in {"", "."} for part in path.parts)
    )


def verify_bank_hashes(bank_json: Path) -> Doc:
    """Rehash each bank asset and scene trace using paths relative to bank.json."""
    bank_json = Path(bank_json)
    bank = _json(bank_json)
    checks: list[Doc] = []
    if not isinstance(bank, dict):
        _add(checks, "bank_document", type(bank).__name__, "JSON object", False)
        return {"status": "failed", "checks": checks}

    assets = bank.get("assets")
    assets_ok = isinstance(assets, dict)
    asset_rows: list[Doc] = []
    if isinstance(assets, dict):
        for asset_id, asset in sorted(assets.items()):
            valid = (
                isinstance(asset, dict)
                and _valid_relative_path(asset.get("path"))
                and isinstance(asset.get("sha256"), str)
            )
            row: Doc = {
                "asset_id": asset_id,
                "path": asset.get("path") if isinstance(asset, dict) else None,
                "expected": asset.get("sha256") if isinstance(asset, dict) else None,
            }
            if valid:
                actual = sha256_file(bank_json.parent / asset["path"])
                row["actual"] = actual
                row["ok"] = actual == asset["sha256"]
            else:
                row["ok"] = False
            asset_rows.append(row)
        assets_ok = all(row["ok"] for row in asset_rows)
    else:
        assets_ok = False
    _add(
        checks,
        "bank_asset_hashes",
        asset_rows,
        "all asset bytes match asset sha256",
        assets_ok,
    )

    scenes = bank.get("scenes")
    scenes_ok = isinstance(scenes, dict)
    trace_rows: list[Doc] = []
    if isinstance(scenes, dict):
        for scene_id, scene in sorted(scenes.items()):
            valid = (
                isinstance(scene, dict)
                and _valid_relative_path(scene.get("trace"))
                and isinstance(scene.get("trace_sha256"), str)
            )
            trace_row: Doc = {
                "scene_id": scene_id,
                "path": scene.get("trace") if isinstance(scene, dict) else None,
                "expected": scene.get("trace_sha256")
                if isinstance(scene, dict)
                else None,
            }
            if valid:
                actual = sha256_file(bank_json.parent / scene["trace"])
                trace_row["actual"] = actual
                trace_row["ok"] = actual == scene["trace_sha256"]
            else:
                trace_row["ok"] = False
            trace_rows.append(trace_row)
        scenes_ok = all(trace_row["ok"] for trace_row in trace_rows)
    else:
        scenes_ok = False
    _add(
        checks,
        "bank_trace_hashes",
        trace_rows,
        "all trace bytes match trace_sha256",
        scenes_ok,
    )
    return {
        "status": "verified" if all(row["ok"] for row in checks) else "failed",
        "checks": checks,
    }


def verify_tree(root: Path, manifest: Path) -> Doc:
    """Check a version 1 SHA-256 manifest and, when present, hashes inside bank.json."""
    root = Path(root)
    manifest = Path(manifest)
    document = _json(manifest)
    checks: list[Doc] = []
    if not isinstance(document, dict):
        _add(checks, "manifest_document", type(document).__name__, "JSON object", False)
        return {"status": "failed", "checks": checks}

    _add(
        checks,
        "manifest_version",
        document.get("version"),
        1,
        document.get("version") == 1,
    )
    files = document.get("files")
    files_ok = isinstance(files, dict)
    invalid_paths = []
    if isinstance(files, dict):
        invalid_paths = [path for path in files if not _valid_relative_path(path)]
    _add(
        checks,
        "manifest_paths",
        invalid_paths,
        "POSIX relative paths without '..'",
        files_ok and not invalid_paths,
    )

    actual_paths = {
        path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()
    }
    declared_paths = set(files) if isinstance(files, dict) else set()
    missing = sorted(declared_paths - actual_paths)
    unlisted = sorted(actual_paths - declared_paths)
    _add(
        checks,
        "manifest_file_set",
        {"missing": missing, "unlisted": unlisted},
        {"missing": [], "unlisted": []},
        files_ok and not missing and not unlisted,
    )

    hash_rows: list[Doc] = []
    hashes_ok = files_ok
    if isinstance(files, dict):
        for relpath, expected in sorted(files.items()):
            valid = _valid_relative_path(relpath) and isinstance(expected, str)
            row: Doc = {"path": relpath, "expected": expected}
            if valid and relpath in actual_paths:
                actual = sha256_file(root / PurePosixPath(relpath))
                row["actual"] = actual
                row["ok"] = actual == expected
            else:
                row["ok"] = False
            hashes_ok = hashes_ok and row["ok"]
            hash_rows.append(row)
    _add(
        checks,
        "manifest_hashes",
        hash_rows,
        "every listed file has the expected SHA-256",
        hashes_ok,
    )

    bank_path = root / "bank.json"
    if bank_path.is_file():
        bank_result = verify_bank_hashes(bank_path)
        _add(
            checks,
            "embedded_bank_hashes",
            bank_result,
            "verified bank assets and traces",
            bank_result["status"] == "verified",
        )
    return {
        "status": "verified" if all(row["ok"] for row in checks) else "failed",
        "checks": checks,
    }
