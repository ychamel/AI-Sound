"""Validate, dispatch and envelope the shared CLI and MCP operation calls."""

from __future__ import annotations

import math
import sys
import traceback
from copy import deepcopy
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from tide.common import TideError
from tide.ops.envelope import failure, success
from tide.ops.handlers import HANDLERS
from tide.ops.paths import resolve_paths
from tide.ops.schemas import DESCRIPTIONS, OP_SCHEMAS

Doc = dict[str, Any]
OP_NAMES = tuple(OP_SCHEMAS)


def catalog() -> list[Doc]:
    """Return operation names, descriptions and strict schemas in registry order."""
    return [
        {
            "name": name,
            "description": DESCRIPTIONS[name],
            "inputSchema": deepcopy(schema),
        }
        for name, schema in OP_SCHEMAS.items()
    ]


def _pointer(parts: list[object]) -> str:
    return "".join(
        "/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts
    )


def _valid_keys_hint(name: str) -> str:
    keys = list(OP_SCHEMAS[name]["properties"])
    return "Valid keys: " + (", ".join(keys) if keys else "none")


def _input_error(name: str, args: dict[str, Any]) -> tuple[str, str] | None:
    schema = OP_SCHEMAS[name]
    properties = schema["properties"]
    unknown = sorted((key for key in args if key not in properties), key=str)
    if unknown:
        key = unknown[0]
        return _pointer([key]), f"unknown key {key!r}"

    errors = list(Draft202012Validator(schema).iter_errors(args))
    if not errors:
        return None
    errors.sort(
        key=lambda error: (list(map(str, error.absolute_path)), error.validator or "")
    )
    error = errors[0]
    parts = list(error.absolute_path)
    message = error.message
    if error.validator == "required":
        missing = sorted(set(error.validator_value) - set(error.instance))
        if missing:
            parts.append(missing[0])
            message = f"missing required property {missing[0]!r}"
    return _pointer(parts), message


def _one_line(value: object, fallback: str = "") -> str:
    message = str(value if value is not None else fallback)
    message = " ".join(message.splitlines()).strip()
    return message or fallback


def _json_value(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise TypeError("result contains a non-finite number")
        return value
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("result object keys must be strings")
        return {key: _json_value(item) for key, item in value.items()}
    raise TypeError(f"result contains non-JSON value {type(value).__name__}")


def _tide_error(name: str, error: TideError) -> Doc:
    return failure(
        name,
        _one_line(getattr(error, "code", None), "INTERNAL_ERROR"),
        _one_line(getattr(error, "path", None)),
        _one_line(getattr(error, "message", None), str(error)),
        _one_line(getattr(error, "hint", None)) or None,
    )


def invoke(name: str, args: Doc) -> Doc:
    """Validate and run an operation, converting all normal exceptions to envelopes."""
    if not isinstance(name, str) or name not in OP_SCHEMAS:
        op_name = _one_line(name, "")
        return failure(
            op_name,
            "UNKNOWN_OPERATION",
            "",
            f"unknown operation {op_name!r}",
            "Valid operations: " + ", ".join(OP_NAMES),
        )
    if not isinstance(args, dict):
        return failure(
            name,
            "INVALID_INPUT",
            "",
            "arguments must be an object",
            "Pass a JSON object with the operation's valid keys.",
        )
    if any(not isinstance(key, str) for key in args):
        return failure(
            name,
            "INVALID_INPUT",
            "",
            "object keys must be strings",
            _valid_keys_hint(name),
        )

    schema = OP_SCHEMAS[name]
    validation_error = _input_error(name, args)
    if validation_error:
        path, message = validation_error
        return failure(name, "INVALID_INPUT", path, message, _valid_keys_hint(name))
    try:
        resolved = resolve_paths(args, schema)
        result = HANDLERS[name](resolved)
        return success(name, _json_value(result))
    except TideError as error:
        return _tide_error(name, error)
    except OSError as error:
        return failure(
            name,
            "IO_ERROR",
            _one_line(getattr(error, "filename", None)),
            _one_line(error, "I/O failure"),
        )
    except Exception as error:  # noqa: BLE001 -- OPS-003 converts uncaught handler failures
        traceback.print_exc(file=sys.stderr)
        return failure(
            name, "INTERNAL_ERROR", "", _one_line(error, type(error).__name__)
        )
