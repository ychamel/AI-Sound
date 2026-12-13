"""Exercise the Tide MCP stdio transport and compare CLI and MCP evidence."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from importlib import import_module
from pathlib import Path
from threading import Timer
from typing import Any

from .workdir import copy_project

Doc = dict[str, Any]


def envelope(value: Doc, op: str, success: bool) -> Doc:
    """Validate both success and actionable failure envelopes."""
    if (
        value.get("version") != 1
        or value.get("op") != op
        or value.get("ok") is not success
    ):
        raise ValueError(f"unexpected {op} envelope: {value}")
    if success:
        if not isinstance(value.get("result"), dict):
            raise ValueError(f"{op} missing result")
    else:
        error = value["error"]
        for key in ("code", "path", "message"):
            if not isinstance(error.get(key), str) or not error[key].strip():
                raise ValueError(f"{op} missing error.{key}")
    return value


def _exchange(
    process: subprocess.Popen[str], calls: list[tuple[str, Doc]]
) -> list[Doc]:
    """Wait for initialization and each tool response before sending the next request."""
    sequence = 0
    reader, writer = process.stdout, process.stdin
    if reader is None or writer is None:
        raise ValueError("missing MCP pipes")

    def request(method: str, params: Doc) -> Doc:
        nonlocal sequence
        sequence += 1
        row = {"jsonrpc": "2.0", "id": sequence, "method": method, "params": params}
        print(json.dumps(row), file=writer, flush=True)
        reply = json.loads(reader.readline())
        if (
            reply.get("jsonrpc") != "2.0"
            or reply.get("id") != sequence
            or "error" in reply
        ):
            raise ValueError(f"MCP {method} failed: {reply}")
        return reply["result"]

    initialization = request(
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "tide-evidence", "version": "1"},
        },
    )
    if initialization.get("protocolVersion") != "2025-06-18":
        raise ValueError("unsupported MCP protocol version")
    print(
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        file=writer,
        flush=True,
    )
    if request("ping", {}) != {}:
        raise ValueError("invalid MCP ping")
    tools = request("tools/list", {})["tools"]
    schemas = {tool["name"]: tool["inputSchema"] for tool in tools}
    expected = {
        tool["name"]: tool["inputSchema"]
        for tool in import_module("tide.ops").catalog()
    }
    if len(tools) != len(schemas) or schemas != expected:
        raise ValueError(
            "MCP tool names or input schemas differ from tide.ops.catalog()"
        )
    values = []
    for name, args in calls:
        result = request("tools/call", {"name": name, "arguments": args})
        (content,) = result["content"]
        if content["type"] != "text":
            raise ValueError("expected MCP JSON text")
        value = json.loads(content["text"])
        if result.get("structuredContent", value) != value or result.get(
            "isError", False
        ) is not (not value["ok"]):
            raise ValueError("MCP structuredContent or isError disagrees with text")
        values.append(value)
    writer.close()
    if reader.read() or process.wait() != 0:
        raise ValueError("unexpected output or nonzero exit on MCP shutdown")
    return values


def _session(
    argv: list[str], cwd: Path, log: Path, calls: list[tuple[str, Doc]]
) -> list[Doc]:
    with (
        log.open("a", encoding="utf-8") as stderr,
        subprocess.Popen(
            argv,
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=stderr,
            encoding="utf-8",
        ) as process,
    ):
        timer = Timer(300, process.kill)
        timer.start()
        try:
            return _exchange(process, calls)
        finally:
            timer.cancel()
            if process.poll() is None:
                process.kill()


def _normalize(value: Any, root: Path) -> Any:
    if isinstance(value, dict):
        return {key: _normalize(item, root) for key, item in value.items()}
    if isinstance(value, list):
        return [_normalize(item, root) for item in value]
    if isinstance(value, str) and (
        value == str(root) or value.startswith(str(root) + "/")
    ):
        return value.replace(str(root), "<out>", 1)
    return value


def compare(
    root: Path,
    project: str,
    target: str,
    cli: Callable[[str, Doc, bool], Doc],
    argv: list[str],
    cwd: Path,
    log: Path,
) -> Doc:
    """Use independent project copies, so both caches start empty, and repeat both builds."""
    cli_root, mcp_root = root / "cli", root / "mcp"
    projects = {}
    for path in (cli_root, mcp_root):
        projects[path] = copy_project(project, path / "project")
        (path / "out").mkdir()
    cases = {
        "validate": ("validate", {"project": None}),
        "health": ("health", {}),
        "invalid": ("validate", {}),
        "cold": ("build", {"project": None, "target": target}),
        "warm": ("build", {"project": None, "target": target}),
    }

    def calls(path: Path) -> list[tuple[str, Doc]]:
        def fill(op: str, args: Doc) -> Doc:
            filled = {
                key: projects[path] if key == "project" else value
                for key, value in args.items()
            }
            return {**filled, "out": str(path / "out")} if op == "build" else filled

        return [(op, fill(op, args)) for op, args in cases.values()]

    local = [
        cli(op, args, label != "invalid")
        for label, (op, args) in zip(cases, calls(cli_root), strict=True)
    ]
    remote = _session(argv, cwd, log, calls(mcp_root))
    observed: Doc = {"catalog_matches": True, "operations": []}
    for label, left, right in zip(cases, local, remote, strict=True):
        if left["op"] == "build":
            counters = [item["result"]["cache"] for item in (left, right)]
            observed[label] = [dict(cache) for cache in counters]
            for cache in counters:
                if (cache["hits"] > 0, cache["misses"] > 0) != (
                    label == "warm",
                    label == "cold",
                ):
                    raise ValueError(
                        f"unexpected CLI/MCP {label} cache state: {counters}"
                    )
                del cache["hits"], cache["misses"]
        if _normalize(left, cli_root) != _normalize(right, mcp_root):
            raise ValueError(f"CLI/MCP mismatch for {label}: {left} vs {right}")
        observed["operations"].append(label)
    return observed
