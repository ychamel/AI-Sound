"""Tests for MCP JSON-RPC protocol handling and stdio serving."""

from __future__ import annotations

import json
import subprocess
import sys
from io import StringIO
from pathlib import Path
from typing import Any

import pytest

from conftest import DRIVER, ROOT
from tide import __version__
from tide.mcp import protocol
from tide.mcp.protocol import handle_message
from tide.mcp.server import serve

SUPPORTED_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")


def rpc(
    method: str,
    params: dict[str, Any] | None = None,
    request_id: int = 1,
) -> dict[str, Any]:
    message: dict[str, Any] = {"jsonrpc": "2.0", "method": method, "id": request_id}
    if params is not None:
        message["params"] = params
    return message


def test_initialize_negotiates_supported_and_unknown_versions() -> None:
    for version in SUPPORTED_VERSIONS:
        response = handle_message(rpc("initialize", {"protocolVersion": version}))
        assert response is not None
        assert response["result"] == {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "tide", "version": __version__},
        }

    response = handle_message(rpc("initialize", {"protocolVersion": "future-version"}))
    assert response is not None
    assert response["result"]["protocolVersion"] == SUPPORTED_VERSIONS[0]


def test_notifications_have_no_response_and_ping_is_empty() -> None:
    assert (
        handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
        is None
    )
    assert handle_message({"jsonrpc": "2.0", "method": "notifications/custom"}) is None

    response = handle_message(rpc("ping"))
    assert response == {"jsonrpc": "2.0", "id": 1, "result": {}}


def test_tools_list_is_the_operation_catalog(fake_libs: None) -> None:
    from tide.ops import catalog

    response = handle_message(rpc("tools/list", {}))
    assert response is not None
    assert response["result"]["tools"] == catalog()


def test_tools_call_matches_invoke_success_and_failure(
    fake_libs: None, project: Path
) -> None:
    from tide.ops import invoke

    valid_args: dict[str, Any] = {"project": str(project)}
    requests = (
        ("health", {}),
        ("validate", valid_args),
        ("validate", {"bogus": 1}),
    )
    for name, args in requests:
        response = handle_message(rpc("tools/call", {"name": name, "arguments": args}))
        assert response is not None
        result = response["result"]
        expected = invoke(name, args)
        assert result["structuredContent"] == expected
        assert json.loads(result["content"][0]["text"]) == expected
        assert result["content"][0]["text"] == json.dumps(
            expected, separators=(",", ":"), ensure_ascii=False
        )
        assert result["isError"] is (not expected["ok"])


def test_unknown_tool_is_an_operation_error(fake_libs: None) -> None:
    response = handle_message(rpc("tools/call", {"name": "missing", "arguments": {}}))
    assert response is not None
    result = response["result"]
    assert result["isError"] is True
    assert result["structuredContent"]["error"]["code"] == "UNKNOWN_OPERATION"


def test_worker_offline_error_is_returned_by_tools_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tide.ops.envelope import failure

    args: dict[str, Any] = {"kind": "music", "prompt": "bell"}
    envelope = failure(
        "generate",
        "WORKER_UNAVAILABLE",
        "$TIDE_WORKER_SOCKET",
        "worker socket not found",
        "Start the worker.",
    )
    calls: list[tuple[str, dict[str, Any]]] = []

    def offline_invoke(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        calls.append((name, arguments))
        return envelope

    monkeypatch.setattr(protocol, "invoke", offline_invoke)
    response = handle_message(
        rpc("tools/call", {"name": "generate", "arguments": args})
    )
    assert response is not None
    assert calls == [("generate", args)]
    assert response["result"]["structuredContent"] == envelope
    assert response["result"]["isError"] is True


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ([], -32600),
        ({"method": "ping"}, -32600),
        ({"jsonrpc": "1.0", "method": "ping", "id": 1}, -32600),
        ({"jsonrpc": "2.0", "method": "ping", "id": []}, -32600),
        (rpc("unknown"), -32601),
        (rpc("tools/call", {}), -32602),
        (rpc("tools/call", {"name": "health", "arguments": []}), -32602),
        (rpc("tools/list", []), -32602),
    ],
)
def test_invalid_requests_return_jsonrpc_errors(message: object, code: int) -> None:
    response = handle_message(message)
    assert response is not None
    assert response["error"]["code"] == code


def test_exception_in_tool_handler_becomes_internal_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(_name: str, _arguments: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("handler failed")

    monkeypatch.setattr(protocol, "invoke", fail)
    response = handle_message(rpc("tools/call", {"name": "health", "arguments": {}}))
    assert response is not None
    result = response["result"]
    assert result["isError"] is True
    assert result["structuredContent"] == {
        "version": 1,
        "ok": False,
        "op": "health",
        "error": {"code": "INTERNAL_ERROR", "path": "", "message": "handler failed"},
    }


def test_serve_keeps_running_after_malformed_line_and_emits_only_json() -> None:
    stdin = StringIO(
        '{"jsonrpc":"2.0","method":"ping","id":1}\n'
        '{malformed json}\n'
        '{"jsonrpc":"2.0","method":"ping","id":NaN}\n'
        '{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
        '{"jsonrpc":"2.0","method":"ping","id":2}\n'
    )
    stdout = StringIO()
    stderr = StringIO()

    assert serve(stdin, stdout, stderr) == 0
    lines = stdout.getvalue().splitlines()
    responses = [json.loads(line) for line in lines]
    assert [response["id"] for response in responses if "id" in response] == [
        1,
        None,
        None,
        2,
    ]
    assert responses[1]["error"]["code"] == -32700
    assert responses[2]["error"]["code"] == -32700
    assert responses[0]["result"] == responses[3]["result"] == {}
    assert stderr.getvalue() == ""


def test_driver_subprocess_serves_json_rpc_until_eof(fake_libs: None) -> None:
    messages = [
        rpc("initialize", {"protocolVersion": "2025-06-18"}),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        rpc("ping", request_id=2),
        rpc("tools/list", {}, request_id=3),
        rpc("tools/call", {"name": "health", "arguments": {}}, request_id=4),
    ]
    payload = (
        "\n".join(json.dumps(message) for message in messages)
        + "\n{malformed json}\n"
    )
    completed = subprocess.run(
        [sys.executable, str(DRIVER), "mcp"],
        input=payload,
        capture_output=True,
        cwd=ROOT,
        text=True,
        timeout=2,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    responses = [json.loads(line) for line in completed.stdout.splitlines()]
    assert [response["id"] for response in responses] == [1, 2, 3, 4, None]
    assert responses[0]["result"]["protocolVersion"] == "2025-06-18"
    assert responses[1]["result"] == {}
    assert responses[2]["result"]["tools"]
    assert responses[3]["result"]["structuredContent"]["ok"] is True
    assert responses[4]["error"]["code"] == -32700
