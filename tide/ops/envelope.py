"""Construct compact success and failure envelopes for operation calls."""

from __future__ import annotations

from typing import Any


def success(op: str, result: dict[str, Any]) -> dict[str, Any]:
    """Wrap a JSON result in the versioned success envelope."""
    return {"version": 1, "ok": True, "op": op, "result": result}


def failure(
    op: str, code: str, path: str, message: str, hint: str | None = None
) -> dict[str, Any]:
    """Wrap an error in the versioned failure envelope."""
    error: dict[str, Any] = {"code": code, "path": path, "message": message}
    if hint:
        error["hint"] = hint
    return {"version": 1, "ok": False, "op": op, "error": error}
