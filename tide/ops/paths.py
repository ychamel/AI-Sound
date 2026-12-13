"""Resolve schema-annotated path inputs relative to the caller's directory."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def resolve_paths(args: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    """Copy arguments and make every present `x-tide-path` field absolute."""
    resolved = dict(args)
    for name, field in schema["properties"].items():
        if field.get("x-tide-path") is True and name in resolved:
            resolved[name] = Path(resolved[name]).resolve()
    return resolved
