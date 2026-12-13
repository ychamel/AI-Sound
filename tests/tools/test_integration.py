"""Exercise Tide operations across real library, subprocess and review boundaries."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.request import urlopen

import pytest

from tide.common import sha256_file
from tide.common.constants import SAMPLE_RATE
from tide.ops import invoke
from tide.ops.backends import LIBRARIES
from tide.review.proof import prove_duck
from tide.review.server import start

pytestmark = pytest.mark.integration
Doc = dict[str, Any]
EXAMPLE = Path(__file__).resolve().parents[2] / "examples/tide_gate"


def _require(*names: str) -> None:
    for name in names:
        module = LIBRARIES[name]
        pytest.importorskip(
            module, reason=f"OPEN: {module} not merged", exc_type=ModuleNotFoundError
        )


def _read(path: str | Path) -> Doc:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _process(*args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "tide", *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _parity(op: str, args: Doc) -> Doc:
    """Compare an operation on stable inputs, including both MCP representations."""
    direct = invoke(op, args)
    cli = _process(op, "--json", json.dumps(args))
    assert cli.returncode == (0 if direct["ok"] else 1), cli.stderr
    assert json.loads(cli.stdout) == direct
    messages: list[Doc] = [
        {
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "1"},
            },
        },
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/call", "params": {"name": op, "arguments": args}},
    ]
    lines = "".join(json.dumps({"jsonrpc": "2.0", **msg}) + "\n" for msg in messages)
    mcp = _process("mcp", stdin=lines)
    assert mcp.returncode == 0, mcp.stderr
    init, reply = map(json.loads, mcp.stdout.splitlines())
    assert init["result"]["serverInfo"]["name"] == "tide"
    assert reply["id"] == 2
    result = reply["result"]
    assert result["isError"] is (not direct["ok"])
    assert (
        result["structuredContent"]
        == json.loads(result["content"][0]["text"])
        == direct
    )
    return direct


def _success(op: str, args: Doc, *, parity: bool = False) -> Doc:
    response = _parity(op, args) if parity else invoke(op, args)
    assert response["ok"] is True, response
    assert response["version"] == 1 and response["op"] == op
    return response["result"]


@pytest.fixture
def offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _require("worker")
    # Keep the Unix socket name short even under a long pytest base directory.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TIDE_WORKER_SOCKET", "unused.sock")


def test_health(offline: None) -> None:
    health = _success("health", {})
    assert health["cpu_ok"] and health["numpy"] and health["scipy"]
    assert health["python"] == sys.version.split()[0]
    assert health["worker"]["available"] is False
    assert health["worker"]["service"] == "stopped"


def test_generate_offline(offline: None, tmp_path: Path) -> None:
    response = _parity(
        "generate",
        {
            "project": str(tmp_path),
            "kind": "ingredient",
            "prompt": "bell",
            "seed": 7,
            "duration_s": 2,
        },
    )
    assert response["ok"] is False
    assert response["error"]["code"] == "WORKER_UNAVAILABLE"


def test_native_ingest_and_search(tmp_path: Path) -> None:
    _require("store")
    source = min((EXAMPLE / "sources").glob("*.wav"))
    expected = _read(source.with_suffix(".json"))
    metadata = {k: expected[k] for k in ("tags", "pitch_hz", "parents", "provenance")}
    project = str(tmp_path)
    ingested = _success(
        "ingest", {"project": project, "path": str(source), "metadata": metadata}
    )
    digest = sha256_file(source)
    assert ingested["source_id"] == digest
    record = Path(ingested["record"])
    assert record == tmp_path / "sources" / f"{digest}.json"
    assert sha256_file(record.with_suffix(".wav")) == digest
    assert _read(record)["sample_rate"] == expected["sample_rate"]
    result = _success(
        "search", {"project": project, "tags": expected["tags"]}, parity=True
    )
    rights = metadata["provenance"]["rights"]
    assert result["count"] == 1
    assert result["matches"] == [
        {
            **ingested,
            "tags": expected["tags"],
            "pitch_hz": expected["pitch_hz"],
            "duration_s": expected["duration_s"],
            "use": {k: rights[k] for k in ("game", "pack")},
        }
    ]


def _copy(root: Path) -> Path:
    _require("core", "store")
    pytest.importorskip("tide.music", reason="OPEN: tide.music not merged")
    return shutil.copytree(EXAMPLE, root / "project")


@pytest.mark.parametrize("target", ["cue:gate_chime", "event:footstep", "scene:replay"])
def test_validate_build(tmp_path: Path, target: str) -> None:
    args = {"project": str(_copy(tmp_path)), "target": target}
    valid = _success("validate", args, parity=True)
    assert valid["valid"] is True and valid["documents"] > 0
    out = tmp_path / "out"
    args["out"] = str(out)
    built = _success("build", args)
    assert Path(built["bank"]) == out / "bank/bank.json"
    assert _read(built["bank"])["assets"]
    assert _read(built["build"])["target"] == built["target"] == target
    # Cold and warm builds have different cache counters and affected events.
    warm = _success("build", args, parity=True)
    assert warm["cache"]["hits"] > 0 and warm["cache"]["misses"] == 0


@pytest.fixture(scope="module")
def replay(tmp_path_factory: pytest.TempPathFactory) -> Doc:
    root = tmp_path_factory.mktemp("replay")
    out = str(root / "out")
    built = _success(
        "build", {"project": str(_copy(root)), "out": out, "target": "scene:replay"}
    )
    return {"bank": built["bank"], "trace": built["trace"], "out": out}


@pytest.fixture(scope="module")
def audition(replay: Doc) -> Doc:
    return _success("audition", replay)


def test_serve_audition(audition: Doc) -> None:
    for field in ("review", "metrics", "diagnostics", "notes"):
        assert Path(audition[field]).is_file()
    review = Path(audition["review"])
    data = _read(review)
    diagnostics = review.parent / "diagnostics/diagnostics.json"
    assert Path(audition["diagnostics"]) == diagnostics
    server = start(review)
    try:
        with urlopen(server.url + "api/manifest", timeout=10) as response:
            manifest = json.load(response)
        with urlopen(server.url + "api/diagnostics", timeout=10) as response:
            served = json.load(response)
        assert served == _read(diagnostics)
        entry = next(iter(served["entries"].values()))
        image = entry["waveform"]["image"]
        with urlopen(
            server.url + "files/a/diagnostics/" + image, timeout=10
        ) as response:
            assert response.status == 200
            assert response.read() == (diagnostics.parent / image).read_bytes()
    finally:
        server.shutdown()
    assert manifest["target"] == "scene:replay"
    assert manifest["sample_rate"] == SAMPLE_RATE
    assert manifest["frames"] == 960000
    assert manifest["has_metrics"] and manifest["has_diagnostics"]
    assert [v["id"] for v in manifest["variants"]] == ["A", "B"]
    for variant in manifest["variants"]:
        mix = review.parent / data["profiles"][variant["id"]]["mix"]
        assert variant["mix"]["sha256"] == sha256_file(mix)


def test_duck_proof(replay: Doc, audition: Doc) -> None:
    review = Path(audition["review"])
    assert Path(audition["metrics"]) == review.parent / "comparison.json"
    comparison = _read(audition["metrics"])
    proof = prove_duck(review, trace=Path(replay["trace"]), bank=Path(replay["bank"]))
    evidence = proof["evidence"]
    for field in (
        "first_diff_frame",
        "last_diff_frame",
        "unequal_inside",
        "unequal_outside",
    ):
        assert evidence[field] == comparison[field]
    assert evidence["unequal_inside"] > 0 and evidence["unequal_outside"] == 0
    assert evidence["measured_hold_db"] == pytest.approx(-5, abs=0.01)
    assert proof["passed"], proof["issues"]


def test_check_replay(replay: Doc, audition: Doc) -> None:
    checked = _success(
        "check",
        {"bank": replay["bank"], "out": replay["out"], "review": audition["review"]},
        parity=True,
    )
    assert checked["passed"] and _read(checked["report"])["proof"]["passed"]


def test_revision(tmp_path: Path) -> None:
    project = _copy(tmp_path)
    args: Doc = {"project": str(project), "out": str(tmp_path / "out"), "name": "base"}
    pin = _success("revision", {**args, "action": "pin"})
    original = sha256_file(Path(pin["manifest"]))
    path = project / "mix.json"
    mix = _read(path)
    gain = mix["buses"]["music"]["gain_db"]
    mix["buses"]["music"]["gain_db"] -= 1
    path.write_text(json.dumps(mix), encoding="utf-8")
    diff = _success("revision", {**args, "action": "diff"}, parity=True)
    assert diff["changes"]["changed"] == ["mix:music"]
    args["items"] = ["mix:music"]
    kept = _success("revision", {**args, "action": "keep"})
    assert kept["manifest"] != pin["manifest"]
    assert _read(kept["manifest"])["parent"] == "base"
    assert sha256_file(Path(pin["manifest"])) == original
    _success("revision", {**args, "action": "restore"})
    assert _read(path)["buses"]["music"]["gain_db"] == gain


@pytest.mark.parametrize("use", ["game", "pack"])
def test_export_and_check(use: str, replay: Doc, audition: Doc) -> None:
    _require("release")
    args = {"bank": replay["bank"], "out": replay["out"], "use": use}
    exported = _success("export", args, parity=True)
    assert exported["included"] > 0 and Path(exported["report"]).is_file()
    checked = _success(
        "check",
        {**args, "bank": exported["bank"], "review": audition["review"]},
        parity=True,
    )
    assert checked["passed"] and checked["release"]["valid"]
    assert checked["release"]["use"] == use
