"""Newline-delimited JSON-RPC MCP server over stdio (stub; T4)."""

from __future__ import annotations

from typing import TextIO


def serve(stdin: TextIO, stdout: TextIO, stderr: TextIO) -> int:
    raise NotImplementedError("T4")
