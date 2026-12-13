"""Strict v1 input schemas for every public Tide operation."""

from __future__ import annotations

from typing import Any

Schema = dict[str, Any]


def _path() -> Schema:
    return {"type": "string", "x-tide-path": True}


def _string(description: str | None = None) -> Schema:
    schema: Schema = {"type": "string"}
    if description:
        schema["description"] = description
    return schema


def _array(item: Schema) -> Schema:
    return {"type": "array", "items": item}


def _object(properties: dict[str, Schema], required: list[str] | None = None) -> Schema:
    schema: Schema = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    return schema


OP_SCHEMAS: dict[str, Schema] = {
    "health": _object({}),
    "validate": _object({"project": _path(), "target": _string()}, ["project"]),
    "inspect": _object({"project": _path(), "events": _array(_string())}, ["project"]),
    "ingest": _object(
        {"project": _path(), "path": _path(), "metadata": {"type": "object"}},
        ["project", "path", "metadata"],
    ),
    "search": _object(
        {
            "project": _path(),
            "query": _string(),
            "tags": _array(_string()),
            "limit": {"type": "integer", "default": 10},
        },
        ["project"],
    ),
    "generate": _object(
        {
            "project": _path(),
            "kind": {"type": "string", "enum": ["ingredient", "texture", "music"]},
            "prompt": _string(),
            "seed": {"type": "integer"},
            "duration_s": {"type": "number", "exclusiveMinimum": 0},
            "tags": _array(_string()),
            "conditioning_id": _string(),
            "settings": {"type": "object"},
        },
        ["project", "kind", "prompt", "seed", "duration_s"],
    ),
    "job": _object(
        {
            "job_id": _string(),
            "action": {"type": "string", "enum": ["status", "cancel"]},
        },
        ["job_id", "action"],
    ),
    "build": _object(
        {
            "project": _path(),
            "out": _path(),
            "target": {
                "type": "string",
                "pattern": "^(cue|event|score|scene):[a-z][a-z0-9_.-]{0,63}$",
            },
            "pin": _path(),
        },
        ["project", "out", "target"],
    ),
    "revision": _object(
        {
            "project": _path(),
            "out": _path(),
            "name": _string(),
            "action": {"type": "string", "enum": ["pin", "diff", "keep", "restore"]},
            "items": _array(_string()),
        },
        ["project", "out", "name", "action"],
    ),
    "audition": _object(
        {"bank": _path(), "out": _path(), "trace": _path()}, ["bank", "out"]
    ),
    "check": _object(
        {
            "bank": _path(),
            "out": _path(),
            "review": _path(),
            "engine": _path(),
            "use": {"type": "string", "enum": ["game", "pack"]},
        },
        ["bank", "out"],
    ),
    "export": _object(
        {
            "bank": _path(),
            "out": _path(),
            "use": {"type": "string", "enum": ["game", "pack"]},
        },
        ["bank", "out", "use"],
    ),
}

for _action in ("keep", "restore"):
    OP_SCHEMAS["revision"]["allOf"] = OP_SCHEMAS["revision"].get("allOf", []) + [
        {
            "if": {
                "properties": {"action": {"const": _action}},
                "required": ["action"],
            },
            "then": {"required": ["items"], "properties": {"items": {"minItems": 1}}},
        }
    ]

PATH_FIELDS: dict[str, tuple[str, ...]] = {
    operation: tuple(
        name
        for name, field in schema["properties"].items()
        if field.get("x-tide-path") is True
    )
    for operation, schema in OP_SCHEMAS.items()
}

DESCRIPTIONS: dict[str, str] = {
    "health": "Report CPU dependencies, Godot availability and worker health.",
    "validate": "Validate the authored project, optionally for one target.",
    "inspect": "Compare requested game events with authored event and cue mappings.",
    "ingest": "Register a source file and its metadata.",
    "search": "Search ingested sources by text and tags.",
    "generate": "Submit a source generation job to the worker.",
    "job": "Read or cancel a worker job.",
    "build": "Build one authored target into a bank.",
    "revision": "Pin, compare, keep or restore project revisions.",
    "audition": "Compare a bank and materialize review artifacts.",
    "check": "Run bank, audio and optional release checks.",
    "export": "Export a bank for a specified use.",
}
