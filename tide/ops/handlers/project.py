"""Dispatch project operations to the core library and pure inspector."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from tide.ops.backends import library
from tide.ops.inspect_project import inspect_events


def validate(args: dict[str, Any]) -> dict[str, Any]:
    """Validate the project using the core library."""
    return library("core").validate(args["project"], target=args.get("target"))


def inspect(args: dict[str, Any]) -> dict[str, Any]:
    """Inspect authored events and their cue references without writing files."""
    return inspect_events(args["project"], args.get("events"))


def build(args: dict[str, Any]) -> dict[str, Any]:
    """Build the selected target using the core library."""
    return library("core").build(
        args["project"], args["out"], args["target"], pin=args.get("pin")
    )


def revision(args: dict[str, Any]) -> dict[str, Any]:
    """Run a revision operation using the core library."""
    return library("core").revision(
        args["project"],
        args["out"],
        args["action"],
        args["name"],
        items=args.get("items"),
    )


HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "validate": validate,
    "inspect": inspect,
    "build": build,
    "revision": revision,
}
