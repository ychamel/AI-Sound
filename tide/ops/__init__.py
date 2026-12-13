"""Typed operation registry shared by the CLI, MCP and review server."""

from __future__ import annotations

from typing import Any

Doc = dict[str, Any]


def catalog() -> list[Doc]:
    """Return `{name, description, inputSchema}` for every operation, in registry order."""
    raise NotImplementedError("T1: tide.ops.registry")


def invoke(name: str, args: Doc) -> Doc:
    """Run one operation and return its envelope; never raises for expected failures."""
    raise NotImplementedError("T1: tide.ops.registry")
