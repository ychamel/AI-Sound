"""Typed operation registry shared by the CLI, MCP and review server."""

from __future__ import annotations

from typing import Any

from tide.ops.registry import catalog, invoke

Doc = dict[str, Any]

__all__ = ["Doc", "catalog", "invoke"]
