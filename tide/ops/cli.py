"""Parse schema-driven command-line operations and print their envelopes."""

from __future__ import annotations

import argparse
import json
import math
from typing import Any

from tide.ops.envelope import failure

Schema = dict[str, Any]


class _InputError(ValueError):
    """A command-line value that cannot be converted to an operation argument."""

    def __init__(self, path: str, message: str) -> None:
        super().__init__(message)
        self.path = path


def _pointer(key: str) -> str:
    return "/" + key.replace("~", "~0").replace("/", "~1")


def _reject_json_constant(value: str) -> Any:
    raise ValueError(f"non-finite number {value}")


def _json_loads(raw: str, path: str, label: str) -> Any:
    try:
        return json.loads(raw, parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, ValueError) as error:
        raise _InputError(path, f"{label} must be valid JSON: {error}") from error


def _convert_value(raw: str, schema: Schema, key: str) -> Any:
    field_type = schema.get("type")
    path = _pointer(key)
    if field_type == "object":
        return _json_loads(raw, path, f"--{key.replace('_', '-')} value")
    if field_type == "integer":
        try:
            return int(raw)
        except ValueError as error:
            message = f"--{key.replace('_', '-')} must be an integer"
            raise _InputError(path, message) from error
    if field_type == "number":
        try:
            value = float(raw)
        except ValueError as error:
            message = f"--{key.replace('_', '-')} must be a number"
            raise _InputError(path, message) from error
        if not math.isfinite(value):
            message = f"--{key.replace('_', '-')} must be a finite number"
            raise _InputError(path, message)
        return value
    if field_type == "boolean":
        if raw.lower() == "true":
            return True
        if raw.lower() == "false":
            return False
        raise _InputError(path, f"--{key.replace('_', '-')} must be true or false")
    return raw


def _convert_array(raw_values: list[str], schema: Schema, key: str) -> list[Any]:
    path = _pointer(key)
    option = f"--{key.replace('_', '-')}"
    array_literals = [value.lstrip().startswith("[") for value in raw_values]
    if any(array_literals):
        if len(raw_values) != 1:
            message = f"{option} cannot mix an array literal with repeated values"
            raise _InputError(path, message)
        value = _json_loads(raw_values[0], path, f"{option} value")
        if not isinstance(value, list):
            raise _InputError(path, f"{option} JSON value must be an array")
        return value
    item_schema = schema.get("items", {})
    return [_convert_value(value, item_schema, key) for value in raw_values]


def _add_schema_argument(
    parser: argparse.ArgumentParser, key: str, schema: Schema
) -> None:
    option = f"--{key.replace('_', '-')}"
    field_type = schema.get("type")
    help_text = schema.get("description") or f"Value of type {field_type or 'JSON'}."
    if field_type == "boolean":
        parser.add_argument(
            option,
            dest=key,
            action="store_const",
            const=True,
            default=None,
            help=help_text,
        )
        parser.add_argument(
            f"--no-{key.replace('_', '-')}",
            dest=key,
            action="store_const",
            const=False,
            help=f"Set {key.replace('_', '-')} to false.",
        )
    elif field_type == "array":
        parser.add_argument(
            option, dest=key, action="append", metavar="VALUE", help=help_text
        )
    else:
        parser.add_argument(option, dest=key, metavar="VALUE", help=help_text)


def _operation_parser(
    name: str, description: str, properties: dict[str, Schema]
) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=f"python -m tide {name}",
        description=description,
        allow_abbrev=False,
    )
    parser.add_argument(
        "--json",
        dest="json_values",
        action="append",
        metavar="OBJECT",
        help="Supply the complete operation arguments as a JSON object.",
    )
    for key, schema in properties.items():
        _add_schema_argument(parser, key, schema)
    return parser


def _top_help(operations: list[dict[str, Any]]) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tide",
        description="Run a Tide operation or start a long-lived process command.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    operation_help = "\n".join(
        f"  {operation['name']:<10} {operation['description']}"
        for operation in operations
    )
    parser.epilog = (
        "Operations:\n"
        f"{operation_help}\n\n"
        "Process commands:\n"
        "  mcp\n"
        "  serve --review PATH [--other PATH] [--port N] [--host H]"
    )
    parser.print_help()
    return 0


def _print_envelope(envelope: dict[str, Any], exit_code: int | None = None) -> int:
    print(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")))
    if exit_code is not None:
        return exit_code
    return 0 if envelope.get("ok") is True else 1


def _invalid_input(name: str, path: str, message: str) -> dict[str, Any]:
    return failure(
        name,
        "INVALID_INPUT",
        path,
        message,
        "Pass values that match the operation input schema.",
    )


def main(argv: list[str]) -> int:
    """Run one registered operation or print the schema-driven help text."""
    from tide.ops.registry import catalog, invoke

    operations = catalog()
    if not argv or argv[0] in ("-h", "--help"):
        if not argv:
            return _print_envelope(invoke("", {}), 2)
        return _top_help(operations)

    name, *raw_arguments = argv
    operation = next((entry for entry in operations if entry["name"] == name), None)
    if operation is None:
        return _print_envelope(invoke(name, {}), 2)

    properties = operation["inputSchema"]["properties"]
    parser = _operation_parser(name, operation["description"], properties)
    namespace = parser.parse_args(raw_arguments)
    raw_json = namespace.json_values
    supplied_flags = {
        key: getattr(namespace, key)
        for key in properties
        if getattr(namespace, key) is not None
    }
    if raw_json is not None and supplied_flags:
        return _print_envelope(
            _invalid_input(name, "", "--json cannot be combined with operation flags")
        )
    if raw_json is not None and len(raw_json) != 1:
        return _print_envelope(
            _invalid_input(name, "", "--json may be supplied only once")
        )

    try:
        if raw_json is not None:
            arguments = _json_loads(raw_json[0], "", "--json value")
        else:
            arguments = {}
            for key, schema in properties.items():
                value = getattr(namespace, key)
                if value is None:
                    continue
                if schema.get("type") == "array":
                    arguments[key] = _convert_array(value, schema, key)
                else:
                    arguments[key] = _convert_value(value, schema, key)
    except _InputError as error:
        return _print_envelope(_invalid_input(name, error.path, str(error)))

    return _print_envelope(invoke(name, arguments))
