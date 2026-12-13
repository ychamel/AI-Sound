"""Read and write bank trees: bank.json, audio/<hash>.wav, traces/<scene>.json, reports.

The only module in tide.release that touches the filesystem layout of a bank.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tide.common import TideError, sha256_file

Doc = dict[str, Any]


def write_json(path: Path, value: object) -> str:
    """Write stable pretty JSON (sorted keys, 2-space indent, trailing newline); return its sha256."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")
    return sha256_file(path)


def read_json(path: Path) -> Doc:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise TideError("IO_ERROR", str(path), f"cannot read file: {exc.strerror}", "Check the path.") from exc
    except ValueError as exc:
        raise TideError("INVALID_DOCUMENT", str(path), f"invalid JSON: {exc}", "Rebuild the bank.") from exc


def read_bank(bank_path: Path) -> Doc:
    """Parse bank.json and require version 1 with the contract's top-level maps."""
    bank = read_json(bank_path)
    if bank.get("version") != 1:
        raise TideError("UNSUPPORTED_VERSION", f"{bank_path}#/version", f"bank version {bank.get('version')!r}",
                        "Supported version is 1.")
    for key in ("assets", "sources", "cues", "events", "scores", "mix", "scenes"):
        if key not in bank:
            raise TideError("INVALID_DOCUMENT", f"{bank_path}#/{key}", "required bank field is missing",
                            "Rebuild the bank with `build`.")
    return bank


def read_traces(bank_path: Path, bank: Doc) -> dict[str, Doc]:
    """Load every scene trace named by the bank, checking trace_sha256 against the bytes."""
    traces: dict[str, Doc] = {}
    for scene_id, scene in sorted(bank["scenes"].items()):
        path = Path(bank_path).parent / scene["trace"]
        if sha256_file(path) != scene["trace_sha256"]:
            raise TideError("INVALID_DOCUMENT", f"{bank_path}#/scenes/{scene_id}/trace_sha256",
                            f"trace bytes of {scene['trace']} do not match trace_sha256", "Rebuild the bank.")
        traces[scene_id] = read_json(path)
    return traces


def verify_audio_files(bank_path: Path, bank: Doc) -> None:
    """Fail with INVALID_DOCUMENT/IO_ERROR when an asset file is missing or its sha256 differs."""
    root = Path(bank_path).parent
    for asset_id, asset in sorted(bank["assets"].items()):
        path = root / asset["path"]
        if sha256_file(path) != asset["sha256"] or asset["sha256"] != asset_id:
            raise TideError("INVALID_DOCUMENT", f"{bank_path}#/assets/{asset_id}",
                            f"{asset['path']} bytes do not match the asset hash", "Rebuild the bank.")
