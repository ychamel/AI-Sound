"""Report local CPU dependencies, Godot and worker availability."""

from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from typing import Any

from tide.common import TideError
from tide.ops.backends import library


def _dependency(module: str, distribution: str) -> tuple[bool, str | None]:
    try:
        importlib.import_module(module)
    except Exception:  # noqa: BLE001 -- importability may fail with arbitrary dependency errors
        return False, None
    try:
        return True, metadata.version(distribution)
    except metadata.PackageNotFoundError:
        return True, None
    except Exception:  # noqa: BLE001 -- missing package metadata does not break health
        return True, None


def _godot() -> dict[str, Any]:
    configured = os.environ.get("GODOT_BIN")
    executable = shutil.which(configured) if configured else shutil.which("godot")
    if executable is None and configured:
        candidate = Path(configured)
        if candidate.is_file() and os.access(candidate, os.X_OK):
            executable = str(candidate.resolve())
    if executable is None:
        return {"found": False, "path": None, "version": None}

    try:
        result = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"found": True, "path": executable, "version": None}
    version = result.stdout.strip() or result.stderr.strip() or None
    return {"found": True, "path": executable, "version": version}


def _worker() -> dict[str, Any]:
    try:
        return library("worker").probe()
    except TideError as error:
        if error.code == "INTERNAL_ERROR":
            return {"available": False, "reason": "tide.worker not installed"}
        return {"available": False, "reason": str(error)}
    except Exception as error:  # noqa: BLE001 -- health remains available if probing fails
        return {
            "available": False,
            "reason": " ".join(str(error).splitlines()) or type(error).__name__,
        }


def health(args: dict[str, Any]) -> dict[str, Any]:
    """Return dependency versions and non-fatal service availability."""
    del args
    numpy_ok, numpy_version = _dependency("numpy", "numpy")
    scipy_ok, scipy_version = _dependency("scipy", "scipy")
    jsonschema_ok, _ = _dependency("jsonschema", "jsonschema")
    return {
        "cpu_ok": numpy_ok and scipy_ok and jsonschema_ok,
        "python": sys.version.split()[0],
        "numpy": numpy_version,
        "scipy": scipy_version,
        "godot": _godot(),
        "worker": _worker(),
    }


HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {"health": health}
