"""Check documented Tide commands against the operation registry schemas."""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from tide.ops.registry import catalog

ROOT = Path(__file__).resolve().parents[2]
DOCS = (
    ROOT / "skills/tide-studio/SKILL.md",
    ROOT / "skills/tide-studio/examples.md",
    ROOT / "skills/tide-review/SKILL.md",
    ROOT / "docs/operations.md",
    ROOT / "docs/review.md",
)
BASH_BLOCK = re.compile(r"```bash\s*\n(.*?)```", re.DOTALL)
SERVE_FLAGS = {"--review", "--other", "--port", "--host"}
HELP_FLAGS = {"-h", "--help"}


def _commands() -> list[tuple[Path, int, str]]:
    commands: list[tuple[Path, int, str]] = []
    for path in DOCS:
        content = path.read_text(encoding="utf-8")
        for block in BASH_BLOCK.finditer(content):
            start_line = content.count("\n", 0, block.start()) + 1
            for offset, line in enumerate(block.group(1).splitlines()):
                command = line.strip()
                if command.startswith("python -m tide"):
                    commands.append((path, start_line + offset + 1, command))
    return commands


def _operation_flags(schema: dict[str, Any]) -> set[str]:
    flags = {"--" + key.replace("_", "-") for key in schema["properties"]}
    for key, value in schema["properties"].items():
        if value.get("type") == "boolean":
            flags.add("--no-" + key.replace("_", "-"))
    return flags


def test_fenced_tide_commands_use_catalog_flags_and_json_schemas() -> None:
    operations = {entry["name"]: entry["inputSchema"] for entry in catalog()}
    commands = _commands()
    assert commands, "expected at least one fenced bash Tide command"

    for path, line_number, command in commands:
        context = f"{path.relative_to(ROOT)}:{line_number}: {command}"
        tokens = shlex.split(command)
        assert tokens[:3] == ["python", "-m", "tide"], context
        assert len(tokens) >= 4, context
        operation = tokens[3]
        arguments = tokens[4:]

        if operation == "mcp":
            assert not arguments, context
            continue
        if operation == "serve":
            allowed = SERVE_FLAGS | HELP_FLAGS
        else:
            assert operation in operations, context
            schema = operations[operation]
            if "--json" in arguments:
                assert arguments[0] == "--json" and len(arguments) == 2, context
                try:
                    value = json.loads(arguments[1])
                except json.JSONDecodeError as error:
                    message = f"{context}: invalid --json literal"
                    raise AssertionError(message) from error
                errors = list(Draft202012Validator(schema).iter_errors(value))
                assert not errors, f"{context}: {errors[0].message}"
                continue
            allowed = _operation_flags(schema) | HELP_FLAGS

        index = 0
        while index < len(arguments):
            flag = arguments[index]
            if flag in HELP_FLAGS:
                index += 1
                continue
            assert flag in allowed, f"{context}: unknown flag {flag}"
            assert index + 1 < len(arguments), f"{context}: missing value for {flag}"
            index += 2
