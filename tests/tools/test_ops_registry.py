"""Tests for the public operation registry and its error envelope."""

from __future__ import annotations

from typing import Any

import pytest
from jsonschema import Draft202012Validator

from tide.common import TideError
from tide.ops import registry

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

VALID_ARGS: dict[str, dict[str, Any]] = {
    "health": {},
    "validate": {"project": "project"},
    "inspect": {"project": "project"},
    "ingest": {"project": "project", "path": "source.wav", "metadata": {}},
    "search": {"project": "project"},
    "generate": {
        "project": "project",
        "kind": "music",
        "prompt": "bell",
        "seed": 1,
        "duration_s": 1.0,
    },
    "job": {"job_id": "job-1", "action": "status"},
    "build": {"project": "project", "out": "out", "target": "cue:bell"},
    "revision": {"project": "project", "out": "out", "name": "r1", "action": "diff"},
    "audition": {"bank": "bank.json", "out": "out"},
    "check": {"bank": "bank.json", "out": "out"},
    "export": {"bank": "bank.json", "out": "out", "use": "game"},
}


def test_catalog_order_and_schemas() -> None:
    catalog = registry.catalog()

    assert [operation["name"] for operation in catalog] == OPERATIONS
    for operation in catalog:
        Draft202012Validator.check_schema(operation["inputSchema"])


@pytest.mark.parametrize("name", OPERATIONS)
def test_rejects_unknown_key(name: str) -> None:
    args = {**VALID_ARGS[name], "unknown_key": True}

    envelope = registry.invoke(name, args)

    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert envelope["error"]["path"] == "/unknown_key"
    assert "unknown_key" in envelope["error"]["message"]
    assert all(key in envelope["error"]["hint"] for key in VALID_ARGS[name])


@pytest.mark.parametrize("name", OPERATIONS)
def test_rejects_non_object_args(name: str) -> None:
    envelope = registry.invoke(name, [])  # type: ignore[arg-type]

    assert envelope == {
        "version": 1,
        "ok": False,
        "op": name,
        "error": {
            "code": "INVALID_INPUT",
            "path": "",
            "message": "arguments must be an object",
            "hint": "Pass a JSON object with the operation's valid keys.",
        },
    }


@pytest.mark.parametrize(
    "name", [operation for operation in OPERATIONS if operation != "health"]
)
def test_rejects_wrong_type(name: str) -> None:
    args = dict(VALID_ARGS[name])
    wrong_type = next(iter(args))
    args[wrong_type] = 7

    envelope = registry.invoke(name, args)

    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert envelope["error"]["path"] == f"/{wrong_type}"


@pytest.mark.parametrize(
    "name", [operation for operation in OPERATIONS if operation != "health"]
)
def test_rejects_missing_required_property(name: str) -> None:
    args = dict(VALID_ARGS[name])
    missing = next(key for key in args if key in {"project", "job_id", "bank"})
    del args[missing]

    envelope = registry.invoke(name, args)

    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert envelope["error"]["path"] == f"/{missing}"


def test_relative_paths_resolve_from_current_directory(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(
        registry.HANDLERS, "validate", lambda args: {"project": args["project"]}
    )

    envelope = registry.invoke("validate", {"project": "relative/project"})

    assert envelope["ok"] is True
    assert envelope["result"]["project"] == str(
        (tmp_path / "relative/project").resolve()
    )


def test_success_and_failure_envelopes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(registry.HANDLERS, "health", lambda args: {"alive": True})

    success = registry.invoke("health", {})
    failure = registry.invoke("missing-operation", {})

    assert success == {
        "version": 1,
        "ok": True,
        "op": "health",
        "result": {"alive": True},
    }
    assert failure["version"] == 1 and failure["ok"] is False
    assert failure["op"] == "missing-operation"
    assert failure["error"]["code"] == "UNKNOWN_OPERATION"
    assert failure["error"]["hint"] == "Valid operations: " + ", ".join(OPERATIONS)


@pytest.mark.parametrize(
    ("exception", "code"),
    [
        (
            TideError(
                "BAD_ROUTE", "/route", "route is invalid", "Choose a known route."
            ),
            "BAD_ROUTE",
        ),
        (OSError("disk unavailable"), "IO_ERROR"),
        (ValueError("broken\nvalue"), "INTERNAL_ERROR"),
    ],
)
def test_maps_handler_exceptions(
    exception: Exception,
    code: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(args: dict[str, Any]) -> dict[str, Any]:
        raise exception

    monkeypatch.setitem(registry.HANDLERS, "health", fail)

    envelope = registry.invoke("health", {})
    captured = capsys.readouterr()

    assert envelope["ok"] is False
    assert envelope["error"]["code"] == code
    assert "\n" not in envelope["error"]["message"]
    assert captured.out == ""
    if code == "INTERNAL_ERROR":
        assert "Traceback" in captured.err


def test_revision_keep_requires_items() -> None:
    envelope = registry.invoke(
        "revision",
        {
            "project": "project",
            "out": "out",
            "name": "r1",
            "action": "keep",
        },
    )

    assert envelope["error"]["code"] == "INVALID_INPUT"
    assert envelope["error"]["path"] == "/items"


def test_health_is_ok_when_fake_worker_is_offline(fake_libs) -> None:
    envelope = registry.invoke("health", {})

    assert envelope["ok"] is True
    assert envelope["result"]["worker"]["available"] is False
    assert set(envelope["result"]) == {
        "cpu_ok",
        "python",
        "numpy",
        "scipy",
        "godot",
        "worker",
    }
