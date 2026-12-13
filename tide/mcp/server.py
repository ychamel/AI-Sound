"""Serve newline-delimited MCP JSON-RPC messages over standard I/O."""

from __future__ import annotations

import json
import traceback
from typing import Any, TextIO

from tide.mcp.protocol import handle_message


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant {value}")


def serve(stdin: TextIO, stdout: TextIO, stderr: TextIO) -> int:
    """Read and answer one JSON-RPC message per line until standard input closes."""
    for line in stdin:
        response: dict[str, Any] | None
        try:
            message = json.loads(line, parse_constant=_reject_json_constant)
        except ValueError:
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
        else:
            try:
                response = handle_message(message)
            except Exception:  # noqa: BLE001 -- preserve the stdio session
                traceback.print_exc(file=stderr)
                stderr.flush()
                response = {
                    "jsonrpc": "2.0",
                    "id": message.get("id") if isinstance(message, dict) else None,
                    "error": {"code": -32603, "message": "Internal error"},
                }
        if response is not None:
            serialized = json.dumps(response, separators=(",", ":"), ensure_ascii=False)
            stdout.write(serialized)
            stdout.write("\n")
            stdout.flush()
    return 0
