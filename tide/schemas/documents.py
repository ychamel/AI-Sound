"""Validate one authored document against its kind in the v1 schema, with JSON-pointer paths."""

from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources
from typing import Any

from jsonschema import Draft202012Validator

from tide.common.errors import TideError

KINDS = ("palette", "score", "cue", "event", "mix", "scene")
SCHEMA_FILE = "authoring.v1.schema.json"


@lru_cache(maxsize=1)
def load_schema() -> dict[str, Any]:
    return json.loads(resources.files("tide.schemas").joinpath(SCHEMA_FILE).read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def _validator(kind: str) -> Draft202012Validator:
    schema = load_schema()
    return Draft202012Validator({"$schema": schema["$schema"], "$ref": f"#/$defs/{kind}", "$defs": schema["$defs"]})


def _pointer(parts) -> str:
    return "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in parts)


def _leaf_errors(error) -> list:
    """Descend into the closest oneOf/anyOf branch so paths point at the real field."""
    if not error.context:
        return [error]
    branches: dict[int, list] = {}
    for sub in error.context:
        branches.setdefault(sub.schema_path[0], []).append(sub)
    # A branch whose discriminator (type/op/...) matched has fewer failures than the others.
    closest = min(branches.values(), key=len)
    return [leaf for sub in closest for leaf in _leaf_errors(sub)]


def schema_errors(doc: object, file: str) -> list[TideError]:
    """All schema violations of `doc` as TideErrors located at `<file>#<pointer>`."""
    kind = doc.get("kind") if isinstance(doc, dict) else None
    if kind not in KINDS:
        return [TideError("INVALID_DOCUMENT", f"{file}#/kind", f"unknown document kind {kind!r}",
                          f"Set kind to one of {', '.join(KINDS)}.")]
    version = doc.get("version")
    if version != 1:
        return [TideError("UNSUPPORTED_VERSION", f"{file}#/version", f"version {version!r} is not supported",
                          "Supported version: 1.")]
    errors = sorted((leaf for e in _validator(kind).iter_errors(doc) for leaf in _leaf_errors(e)),
                    key=lambda e: [str(p) for p in e.absolute_path])
    return [TideError("INVALID_DOCUMENT", f"{file}#{_pointer(e.absolute_path)}", e.message,
                      "Match the v1 authoring schema.") for e in errors]


def validate_document(doc: object, file: str) -> None:
    """Raise the first schema violation of `doc`; return None when valid."""
    errors = schema_errors(doc, file)
    if errors:
        raise errors[0]
