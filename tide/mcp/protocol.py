"""Handle MCP JSON-RPC messages and adapt operation calls to MCP tools."""

from __future__ import annotations

import json
import math
from typing import Any

from tide import __version__
from tide.ops import catalog, invoke
from tide.ops.envelope import failure

SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
Doc = dict[str, Any]


def _error_response(request_id: object, code: int, message: str) -> Doc:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def _result_response(request_id: object, result: Doc) -> Doc:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _is_request_id(value: object) -> bool:
    if isinstance(value, bool):
        return False
    return (
        value is None
        or isinstance(value, (str, int))
        or isinstance(value, float)
        and math.isfinite(value)
    )


def _tool_result(name: str, arguments: Doc) -> Doc:
    try:
        envelope = invoke(name, arguments)
    except Exception as error:  # noqa: BLE001 -- return a stable error envelope
        message = " ".join(str(error).splitlines()).strip() or type(error).__name__
        envelope = failure(name, "INTERNAL_ERROR", "", message)
    text = json.dumps(envelope, separators=(",", ":"), ensure_ascii=False)
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": envelope,
        "isError": not envelope["ok"],
    }


def handle_message(message: object) -> Doc | None:
    """Return a JSON-RPC response for one request, or None for a notification."""
    if not isinstance(message, dict):
        return _error_response(None, -32600, "Invalid request")

    request_id = message.get("id")
    if (
        message.get("jsonrpc") != "2.0"
        or not isinstance(message.get("method"), str)
        or ("id" in message and not _is_request_id(request_id))
    ):
        return _error_response(None, -32600, "Invalid request")

    if "id" not in message:
        return None

    method = message["method"]
    params = message.get("params", {})
    if not isinstance(params, dict):
        return _error_response(request_id, -32602, "Invalid params")

    if method == "initialize":
        requested_version = params.get("protocolVersion")
        version = (
            requested_version
            if requested_version in SUPPORTED_PROTOCOL_VERSIONS
            else SUPPORTED_PROTOCOL_VERSIONS[0]
        )
        return _result_response(
            request_id,
            {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "tide", "version": __version__},
            },
        )

    if method.startswith("notifications/"):
        return None
    if method == "ping":
        return _result_response(request_id, {})
    if method == "tools/list":
        return _result_response(request_id, {"tools": catalog()})
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str):
            return _error_response(
                request_id, -32602, "Invalid params: name is required"
            )
        arguments = params.get("arguments", {})
        if not isinstance(arguments, dict):
            return _error_response(
                request_id, -32602, "Invalid params: arguments must be an object"
            )
        return _result_response(request_id, _tool_result(name, arguments))

    return _error_response(request_id, -32601, "Method not found")
