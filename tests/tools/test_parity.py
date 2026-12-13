"""AC1 parity: invoke, CLI subprocess and MCP stdio subprocess return identical envelopes."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import DRIVER, ROOT, run_driver

OPERATIONS = [
    "health",
    "validate",
    "inspect",
    "ingest",
    "search",
    "generate",
    "job",
    "build",
    "revision",
    "audition",
    "check",
    "export",
]


class McpSession:
    """Minimal newline-delimited JSON-RPC client around the real `python -m tide mcp` process."""

    def __init__(self, cwd: Path) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, str(DRIVER), "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=cwd,
        )
        self._id = 0

    def send(
        self, method: str, params: dict[str, Any] | None = None, *, notify: bool = False
    ) -> dict[str, Any] | None:
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if not notify:
            self._id += 1
            message["id"] = self._id
        assert self.proc.stdin and self.proc.stdout
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()
        return None if notify else json.loads(self.proc.stdout.readline())

    def handshake(self) -> None:
        reply = self.send(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "0"},
            },
        )
        assert reply and reply["result"]["serverInfo"]["name"] == "tide"
        self.send("notifications/initialized", notify=True)

    def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        reply = self.send("tools/call", {"name": name, "arguments": arguments})
        assert reply and "result" in reply, reply
        result = reply["result"]
        envelope = result["structuredContent"]
        assert json.loads(result["content"][0]["text"]) == envelope
        assert result["isError"] is (not envelope["ok"])
        return envelope

    def close(self) -> int:
        assert self.proc.stdin
        self.proc.stdin.close()
        return self.proc.wait(timeout=5)


@pytest.fixture
def mcp(tmp_path: Path):
    session = McpSession(tmp_path)
    session.handshake()
    yield session
    session.close()


def cli_envelope(args: dict[str, Any], op: str, cwd: Path) -> dict[str, Any]:
    done = run_driver(op, "--json", json.dumps(args), cwd=cwd)
    assert done.stdout.count("\n") == 1, done
    return json.loads(done.stdout)


def requests(project: Path, tmp_path: Path) -> list[tuple[str, dict[str, Any]]]:
    """Equivalent valid and invalid requests per operation (absolute paths)."""
    out = str(tmp_path / "out")
    return [
        ("health", {}),
        ("validate", {"project": str(project)}),
        ("validate", {"project": str(tmp_path / "missing")}),
        ("validate", {"project": str(project), "bogus": 1}),
        ("inspect", {"project": str(project), "events": ["footstep"]}),
        ("search", {"project": str(project), "query": "chime", "limit": 3}),
        (
            "generate",
            {
                "project": str(project),
                "kind": "ingredient",
                "prompt": "glass",
                "seed": 1,
                "duration_s": 1.5,
            },
        ),
        (
            "generate",
            {
                "project": str(project),
                "kind": "bad",
                "prompt": "x",
                "seed": 1,
                "duration_s": 1,
            },
        ),
        ("job", {"job_id": "j1", "action": "status"}),
        ("build", {"project": str(project), "out": out, "target": "cue:gate_chime"}),
        ("build", {"project": str(project), "out": out, "target": "gate_chime"}),
        (
            "revision",
            {"project": str(project), "out": out, "name": "r1", "action": "diff"},
        ),
        (
            "revision",
            {"project": str(project), "out": out, "name": "r1", "action": "keep"},
        ),
        ("export", {"bank": str(tmp_path / "bank.json"), "out": out, "use": "game"}),
    ]


def test_cli_and_mcp_match_invoke(
    fake_libs,
    project: Path,
    tmp_path: Path,
    mcp: McpSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import tide.ops

    monkeypatch.chdir(tmp_path)
    for op, args in requests(project, tmp_path):
        direct = tide.ops.invoke(op, args)
        assert direct["version"] == 1 and direct["op"] == op
        assert cli_envelope(args, op, tmp_path) == direct, op
        assert mcp.call(op, args) == direct, op


def test_tools_list_equals_catalog(fake_libs, mcp: McpSession) -> None:
    import tide.ops

    catalog = tide.ops.catalog()
    assert [c["name"] for c in catalog] == OPERATIONS
    reply = mcp.send("tools/list", {})
    assert reply and reply["result"]["tools"] == catalog


def test_unknown_key_error_names_the_key(fake_libs, project: Path) -> None:
    import tide.ops

    envelope = tide.ops.invoke("validate", {"project": str(project), "bogus": 1})
    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert envelope["error"]["path"] == "/bogus"


def test_worker_offline_is_the_same_error_everywhere(
    fake_libs, project: Path, tmp_path: Path, mcp: McpSession
) -> None:
    import tide.ops

    args = {
        "project": str(project),
        "kind": "music",
        "prompt": "bell",
        "seed": 7,
        "duration_s": 2,
    }
    envelope = tide.ops.invoke("generate", args)
    assert envelope["error"]["code"] == "WORKER_UNAVAILABLE"
    assert (
        cli_envelope(args, "generate", tmp_path)
        == envelope
        == mcp.call("generate", args)
    )


def test_cli_flag_form_matches_json_form(
    fake_libs, project: Path, tmp_path: Path
) -> None:
    args = {
        "project": str(project),
        "out": str(tmp_path / "o"),
        "name": "r",
        "action": "keep",
        "items": ["mix:music", "score:causeway"],
    }
    by_json = cli_envelope(args, "revision", tmp_path)
    flags = run_driver(
        "revision",
        "--project",
        str(project),
        "--out",
        str(tmp_path / "o"),
        "--name",
        "r",
        "--action",
        "keep",
        "--items",
        "mix:music",
        "--items",
        "score:causeway",
        cwd=tmp_path,
    )
    assert json.loads(flags.stdout) == by_json
    assert flags.returncode == 0 and by_json["ok"] is True


def test_cli_exit_codes_and_clean_mcp_shutdown(
    fake_libs, tmp_path: Path, mcp: McpSession
) -> None:
    done = run_driver(
        "validate",
        "--json",
        json.dumps({"project": str(tmp_path / "none")}),
        cwd=tmp_path,
    )
    assert done.returncode == 1 and json.loads(done.stdout)["ok"] is False
    assert mcp.close() == 0


def test_package_has_no_import_time_side_effects() -> None:
    probe = "import sys, tide.ops, tide.ops.cli, tide.mcp; print('tide.core' in sys.modules, 'scipy' in sys.modules)"
    done = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    assert done.stdout.split() == ["False", "False"], (
        done
    )  # numpy comes with tide.common (OPS-017)
