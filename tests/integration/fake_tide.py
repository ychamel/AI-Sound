"""Subprocess fixture for the CLI, MCP catalog and Godot stress command."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

Doc = dict[str, Any]


def catalog() -> list[Doc]:
    return [
        {"name": name, "inputSchema": {"type": "object", "title": name}}
        for name in [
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
    ]


def _write(path: Path, value: Doc) -> str:
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return str(path)


def _build(out: Path, target: str) -> Doc:
    from tests.release.bankfx import BankBuilder

    warm = (out / "build.json").exists()
    builder = BankBuilder(out / "bank")
    builder.bank["target"] = target
    builder.cue("first_cue", builder.asset("first", sources=[builder.source("source")]))
    changed = (
        os.environ.get("FAKE_MODE") == "drift"
        and "TIDE_WORKER_SOCKET" not in os.environ
    )
    builder.cue(
        "second_cue", builder.asset("second", samples=[10] * 4800 if changed else None)
    )
    builder.event("first_event", ["first_cue"])
    builder.event("second_event", ["second_cue"])
    return {
        "target": target,
        "bank": str(builder.write()),
        "build": _write(out / "build.json", {"target": target}),
        "cache": {"hits": int(warm), "misses": int(not warm)},
        "affected_events": [],
    }


def _result(op: str, args: Doc) -> Doc:
    mode = os.environ.get("FAKE_MODE")
    if op == "health":
        worker: Doc = {"available": False, "reason": "service stopped"}
        if mode == "generation" and "TIDE_WORKER_SOCKET" in os.environ:
            worker = {
                "available": True,
                "model": "fixture",
                "generation_evidence": {"source_id": "sample"},
            }
        return {"cpu_ok": True, "worker": worker}
    if op == "validate":
        return {"valid": True, "documents": 1}
    out = Path(args["out"])
    if op == "build":
        return _build(out, args["target"])
    bank = Path(args["bank"])
    if op == "audition":
        from tests.integration.test_evidence_units import _make_review

        review = _make_review(out)
        if mode == "broken":
            metrics = review.with_name("comparison.json")
            _write(metrics, {})
        return {
            "review": str(review),
            "metrics": str(review.with_name("comparison.json")),
        }
    if op == "export":
        from tide.release import export_bank

        return export_bank(bank, out, args["use"])
    if op == "check":
        use = args.get("use", "review")
        assert json.loads(bank.read_text())["use"] == use
        assert out.name == use
        if use == "review":
            assert Path(args["review"]).is_file()
        else:
            assert bank.parent.name == use
        return {
            "passed": True,
            "issues": 0,
            "diagnostics": [],
            "report": _write(out / "report.json", {"use": use}),
        }
    raise ValueError(op)


def invoke(op: str, args: Doc) -> Doc:
    base = {"version": 1, "op": op}
    if (op == "validate" and not args) or (
        os.environ.get("FAKE_MODE") == "failed" and args.get("target") == "scene:replay"
    ):
        print("fixture rejection", file=sys.stderr)
        return dict(
            base,
            ok=False,
            error={
                "code": "INVALID_INPUT",
                "path": "/project",
                "message": "supply a project",
            },
        )
    return dict(base, ok=True, result=_result(op, args))


def _rpc(method: str, params: Doc) -> Doc:
    if method == "initialize":
        return {
            "protocolVersion": params["protocolVersion"],
            "capabilities": {"tools": {}},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        tools = catalog()
        if os.environ.get("FAKE_MODE") == "schema":
            tools[0]["inputSchema"] = {}
        return {"tools": tools}
    assert method == "tools/call"
    value = invoke(params["name"], params["arguments"])
    if os.environ.get("FAKE_MODE") == "mismatch" and params["name"] == "build":
        value["result"]["affected_events"] = ["changed"]
    if os.environ.get("FAKE_MODE") == "cache" and params["name"] == "build":
        value["result"]["cache"] = {"hits": 1, "misses": 0}
    return {
        "content": [{"type": "text", "text": json.dumps(value)}],
        "isError": not value["ok"],
        "structuredContent": value,
    }


def main() -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    op = sys.argv[1]
    if op == "godot":
        from tests.integration.test_evidence_units import _engine_fixture
        from tide.common import sha256_file

        out = Path(sys.argv[sys.argv.index("--out") + 1])
        bank = Path(sys.argv[sys.argv.index("--bank") + 1])
        report, _, doc = _engine_fixture(out)
        doc["bank_sha256"] = sha256_file(bank)
        _write(report, doc)
        return 0
    if op == "mcp":
        initialized = False
        for line in sys.stdin:
            row = json.loads(line)
            if row["method"] == "notifications/initialized":
                initialized = True
                continue
            assert initialized or row["method"] == "initialize"
            result = _rpc(row["method"], row.get("params", {}))
            print(
                json.dumps({"jsonrpc": "2.0", "id": row["id"], "result": result}),
                flush=True,
            )
        return 0
    assert sys.argv[2] == "--json"
    value = invoke(op, json.loads(sys.argv[3]))
    print(json.dumps(value))
    return int(not value["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
