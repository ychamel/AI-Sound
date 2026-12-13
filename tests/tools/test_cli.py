"""Subprocess checks for the `python -m tide` command-line interface."""

from __future__ import annotations

import json
import subprocess
import sys
import urllib.request
from pathlib import Path

from conftest import DRIVER, ROOT, run_driver


def _flag_arguments(arguments: dict[str, object]) -> list[str]:
    flags: list[str] = []
    for key, value in arguments.items():
        option = key.replace("_", "-")
        if isinstance(value, bool):
            flags.append(f"--{option}" if value else f"--no-{option}")
            continue
        if isinstance(value, (dict, list)):
            raw = json.dumps(value)
        else:
            raw = str(value)
        flags.extend((f"--{option}", raw))
    return flags


def test_help_lists_operations_and_schema_flags() -> None:
    help_result = run_driver("--help")
    assert help_result.returncode == 0
    for operation in (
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
    ):
        assert operation in help_result.stdout

    operation_help = run_driver("generate", "--help")
    assert operation_help.returncode == 0
    assert "--duration-s" in operation_help.stdout
    assert "--conditioning-id" in operation_help.stdout
    assert "--settings" in operation_help.stdout


def test_array_object_and_numeric_flags_match_json(
    project: Path, tmp_path: Path
) -> None:
    revision_args = {
        "project": str(project),
        "out": str(tmp_path / "revision"),
        "name": "r1",
        "action": "keep",
        "items": ["mix:music", "score:causeway"],
    }
    revision_json = run_driver(
        "revision", "--json", json.dumps(revision_args), cwd=tmp_path
    )
    revision_flags = run_driver(
        "revision",
        "--project",
        str(project),
        "--out",
        str(tmp_path / "revision"),
        "--name",
        "r1",
        "--action",
        "keep",
        "--items",
        "mix:music",
        "--items",
        "score:causeway",
        cwd=tmp_path,
    )
    assert json.loads(revision_flags.stdout) == json.loads(revision_json.stdout)

    generate_args = {
        "project": str(project),
        "kind": "ingredient",
        "prompt": "glass bell",
        "seed": 17,
        "duration_s": 1.25,
        "tags": ["metal", "bright"],
        "conditioning_id": "source-1",
        "settings": {"quality": "draft", "variations": 2},
    }
    generate_json = run_driver(
        "generate", "--json", json.dumps(generate_args), cwd=tmp_path
    )
    generate_flags = run_driver(
        "generate",
        "--project",
        str(project),
        "--kind",
        "ingredient",
        "--prompt",
        "glass bell",
        "--seed",
        "17",
        "--duration-s",
        "1.25",
        "--tags",
        '["metal", "bright"]',
        "--conditioning-id",
        "source-1",
        "--settings",
        '{"quality":"draft","variations":2}',
        cwd=tmp_path,
    )
    assert json.loads(generate_flags.stdout) == json.loads(generate_json.stdout)


def test_every_operation_accepts_flags_and_json(project: Path, tmp_path: Path) -> None:
    source = tmp_path / "source.wav"
    source.write_bytes(b"fixture")
    out = tmp_path / "out"
    bank = tmp_path / "bank.json"
    requests = [
        ("health", {}),
        ("validate", {"project": str(project)}),
        ("inspect", {"project": str(project), "events": ["footstep"]}),
        (
            "ingest",
            {
                "project": str(project),
                "path": str(source),
                "metadata": {"tags": ["metal"]},
            },
        ),
        (
            "search",
            {
                "project": str(project),
                "query": "chime",
                "tags": ["metal"],
                "limit": 3,
            },
        ),
        (
            "generate",
            {
                "project": str(project),
                "kind": "ingredient",
                "prompt": "glass bell",
                "seed": 7,
                "duration_s": 1.5,
                "settings": {"quality": "draft"},
            },
        ),
        ("job", {"job_id": "j1", "action": "status"}),
        (
            "build",
            {
                "project": str(project),
                "out": str(out),
                "target": "cue:gate_chime",
            },
        ),
        (
            "revision",
            {
                "project": str(project),
                "out": str(out),
                "name": "r1",
                "action": "keep",
                "items": ["mix:music"],
            },
        ),
        ("audition", {"bank": str(bank), "out": str(out)}),
        ("check", {"bank": str(bank), "out": str(out)}),
        (
            "export",
            {"bank": str(bank), "out": str(out), "use": "game"},
        ),
    ]

    for operation, arguments in requests:
        by_json = run_driver(
            operation,
            "--json",
            json.dumps(arguments),
            cwd=tmp_path,
        )
        by_flags = run_driver(
            operation,
            *_flag_arguments(arguments),
            cwd=tmp_path,
        )
        assert by_json.stdout.count("\n") == 1, operation
        assert by_flags.stdout.count("\n") == 1, operation
        assert by_flags.returncode == by_json.returncode, operation
        assert json.loads(by_flags.stdout) == json.loads(by_json.stdout), operation


def test_bad_json_and_missing_required_fields_are_operation_errors(
    project: Path, tmp_path: Path
) -> None:
    source = tmp_path / "source.wav"
    source.write_bytes(b"fixture")
    malformed = run_driver(
        "ingest",
        "--project",
        str(project),
        "--path",
        str(source),
        "--metadata",
        "{",
        cwd=tmp_path,
    )
    assert malformed.returncode == 1
    assert malformed.stdout.count("\n") == 1
    error = json.loads(malformed.stdout)
    assert error["ok"] is False
    assert error["error"]["code"] == "INVALID_INPUT"
    assert error["error"]["path"] == "/metadata"

    missing = run_driver("validate", cwd=tmp_path)
    assert missing.returncode == 1
    assert json.loads(missing.stdout)["error"]["code"] == "INVALID_INPUT"


def test_json_cannot_be_combined_with_operation_flags(project: Path) -> None:
    result = run_driver(
        "validate", "--json", "{}", "--project", str(project)
    )
    assert result.returncode == 1
    assert json.loads(result.stdout)["error"]["code"] == "INVALID_INPUT"


def test_unknown_operation_and_flag_have_usage_exit_code(tmp_path: Path) -> None:
    unknown_operation = run_driver("not-an-operation", cwd=tmp_path)
    assert unknown_operation.returncode == 2
    assert unknown_operation.stdout.count("\n") == 1
    assert json.loads(unknown_operation.stdout)["error"]["code"] == "UNKNOWN_OPERATION"

    unknown_flag = run_driver("health", "--no-such-flag", cwd=tmp_path)
    assert unknown_flag.returncode == 2
    assert unknown_flag.stdout == ""


def test_serve_prints_url_serves_manifest_and_stops_on_sigterm(tmp_path: Path) -> None:
    review_dir = tmp_path / "review"
    review_dir.mkdir()
    (review_dir / "mix.wav").write_bytes(b"fixture audio")
    review = review_dir / "review.json"
    review.write_text(
        json.dumps(
            {
                "version": 1,
                "target": "fixture",
                "sample_rate": 48000,
                "frames": 1,
                "markers": [],
                "profiles": {"A": {"mix": "mix.wav", "layers": {}}},
            }
        ),
        encoding="utf-8",
    )
    process = subprocess.Popen(
        [
            sys.executable,
            str(DRIVER),
            "serve",
            "--review",
            str(review),
            "--port",
            "0",
        ],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert process.stdout is not None
    try:
        first_line = process.stdout.readline()
        assert first_line.count("\n") == 1
        payload = json.loads(first_line)
        assert payload["review"] == str(review.resolve())
        assert payload["url"].startswith("http://127.0.0.1:")
        with urllib.request.urlopen(
            payload["url"] + "api/manifest", timeout=5
        ) as response:
            manifest = json.load(response)
        assert manifest["target"] == "fixture"
        assert manifest["frames"] == 1

        process.terminate()
        assert process.wait(timeout=5) == 0
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=5)


