"""SourceRecord construction and validation (pure; no file writes)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from tide.common import TideError
from tide.store.layout import SOURCE_ID_PATTERN, check_source_id

Doc = dict[str, Any]

_PROVENANCE_KEYS = {
    "kind",
    "origin",
    "input_hashes",
    "settings",
    "tools",
    "rights",
    "prompt",
    "seed",
    "model",
    "revision",
}
_RIGHTS_KEYS = {"holder", "license", "evidence", "game", "pack", "attribution"}


def _pointer(parts: list[object]) -> str:
    return "metadata" + "".join(
        "/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts
    )


def _invalid(parts: list[object], message: str) -> TideError:
    return TideError(
        "INVALID_INPUT",
        _pointer(parts),
        message,
        "Correct the ingest metadata and retry.",
    )


def _document_error(
    path: str, pointer: list[object], message: str, *, version: bool = False
) -> TideError:
    suffix = "".join(
        "/" + str(part).replace("~", "~0").replace("/", "~1") for part in pointer
    )
    code = "UNSUPPORTED_VERSION" if version else "INVALID_DOCUMENT"
    hint = (
        "Supported version: 1." if version else "Repair the source sidecar and retry."
    )
    return TideError(code, f"{path}#{suffix}", message, hint)


def _nonempty_text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped if stripped else None


def _validate_json_value(value: object, parts: list[object]) -> None:
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _invalid(parts, "must not contain NaN or infinity")
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _validate_json_value(item, [*parts, index])
        return
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise _invalid(parts, "object keys must be strings")
            _validate_json_value(item, [*parts, key])
        return
    raise _invalid(parts, f"contains unsupported JSON value {type(value).__name__}")


def _required(
    mapping: Mapping[str, Any], keys: tuple[str, ...], parts: list[object]
) -> None:
    for key in keys:
        if key not in mapping:
            raise _invalid([*parts, key], "is required")


def _reject_extra(
    mapping: Mapping[str, Any], allowed: set[str], parts: list[object]
) -> None:
    extra = [key for key in mapping if key not in allowed]
    if extra:
        raise _invalid([*parts, min(extra, key=str)], "is not a supported field")


def validate_metadata(metadata: Doc) -> Doc:
    """Normalise ingest metadata `{tags, pitch_hz, provenance, parents}`; raise INVALID_INPUT with the JSON pointer of the first fault.

    Requires provenance per rights.v1 (kind, origin, input_hashes, settings, tools, rights). A `model` contribution also requires
    prompt, seed, model and revision. Rights `holder`, `license`, `evidence` must be nonempty when game or pack is `allow`.
    """
    if not isinstance(metadata, Mapping):
        raise _invalid([], "must be an object")
    required = ("tags", "pitch_hz", "provenance", "parents")
    _required(metadata, required, [])
    _reject_extra(metadata, set(required), [])

    tags = metadata["tags"]
    if not isinstance(tags, list):
        raise _invalid(["tags"], "must be a list of strings")
    normalized_tags: set[str] = set()
    for index, tag in enumerate(tags):
        if not isinstance(tag, str):
            raise _invalid(["tags", index], "must be a string")
        normalized = tag.strip().lower()
        if not normalized:
            raise _invalid(["tags", index], "must not be empty")
        normalized_tags.add(normalized)

    pitch = metadata["pitch_hz"]
    if pitch is not None:
        try:
            pitch_number = float(pitch)
        except (OverflowError, TypeError, ValueError):
            pitch_number = math.nan
        if (
            isinstance(pitch, bool)
            or not isinstance(pitch, (int, float))
            or not math.isfinite(pitch_number)
            or pitch_number <= 0
        ):
            raise _invalid(["pitch_hz"], "must be a positive finite number or null")

    parents = metadata["parents"]
    if not isinstance(parents, list):
        raise _invalid(["parents"], "must be a list of lowercase source ids")
    checked_parents: list[str] = []
    for index, parent in enumerate(parents):
        if not isinstance(parent, str) or SOURCE_ID_PATTERN.fullmatch(parent) is None:
            raise _invalid(
                ["parents", index], "must be a lowercase 64-character source id"
            )
        if parent in checked_parents:
            raise _invalid(["parents", index], "must not be duplicated")
        checked_parents.append(parent)

    provenance = metadata["provenance"]
    if not isinstance(provenance, Mapping):
        raise _invalid(["provenance"], "must be an object")
    provenance_path: list[object] = ["provenance"]
    _required(
        provenance,
        ("kind", "origin", "input_hashes", "settings", "tools", "rights"),
        provenance_path,
    )
    _reject_extra(provenance, _PROVENANCE_KEYS, provenance_path)

    kind = provenance["kind"]
    if kind not in ("synthesis", "score", "recording", "model"):
        raise _invalid(
            [*provenance_path, "kind"], "must be synthesis, score, recording, or model"
        )
    origin = _nonempty_text(provenance["origin"])
    if origin is None:
        raise _invalid([*provenance_path, "origin"], "must be a nonempty string")

    input_hashes = provenance["input_hashes"]
    if not isinstance(input_hashes, list):
        raise _invalid(
            [*provenance_path, "input_hashes"], "must be a list of source hashes"
        )
    checked_hashes: list[str] = []
    for index, input_hash in enumerate(input_hashes):
        if (
            not isinstance(input_hash, str)
            or SOURCE_ID_PATTERN.fullmatch(input_hash) is None
        ):
            raise _invalid(
                [*provenance_path, "input_hashes", index],
                "must be a lowercase 64-character SHA-256 hash",
            )
        checked_hashes.append(input_hash)

    settings = provenance["settings"]
    if not isinstance(settings, Mapping):
        raise _invalid([*provenance_path, "settings"], "must be an object")
    _validate_json_value(settings, [*provenance_path, "settings"])
    tools = provenance["tools"]
    if not isinstance(tools, Mapping) or not tools:
        raise _invalid(
            [*provenance_path, "tools"], "must be a nonempty name-to-version object"
        )
    if any(not isinstance(tool_name, str) for tool_name in tools):
        raise _invalid([*provenance_path, "tools"], "tool names must be strings")
    normalized_tools: dict[str, str] = {}
    for tool_name in sorted(tools):
        tool_version = tools[tool_name]
        if _nonempty_text(tool_name) is None:
            raise _invalid(
                [*provenance_path, "tools", tool_name], "tool name must be nonempty"
            )
        version_text = _nonempty_text(tool_version)
        if version_text is None:
            raise _invalid(
                [*provenance_path, "tools", tool_name],
                "tool version must be a nonempty string",
            )
        normalized_tools[tool_name.strip()] = version_text

    rights = provenance["rights"]
    rights_path: list[object] = [*provenance_path, "rights"]
    if not isinstance(rights, Mapping):
        raise _invalid(rights_path, "must be an object")
    _required(
        rights,
        ("holder", "license", "evidence", "game", "pack", "attribution"),
        rights_path,
    )
    _reject_extra(rights, _RIGHTS_KEYS, rights_path)
    normalized_rights: dict[str, Any] = {}
    for field in ("holder", "license", "attribution"):
        value = rights[field]
        if not isinstance(value, str):
            raise _invalid([*rights_path, field], "must be a string")
        normalized_rights[field] = value.strip()
    for field in ("game", "pack"):
        if rights[field] not in ("allow", "deny", "unknown"):
            raise _invalid([*rights_path, field], "must be allow, deny, or unknown")
        normalized_rights[field] = rights[field]
    evidence = rights["evidence"]
    if not isinstance(evidence, list):
        raise _invalid([*rights_path, "evidence"], "must be a list of strings")
    normalized_evidence: list[str] = []
    for index, item in enumerate(evidence):
        if not isinstance(item, str) or not item.strip():
            raise _invalid(
                [*rights_path, "evidence", index], "must be a nonempty string"
            )
        normalized_evidence.append(item.strip())
    normalized_rights["evidence"] = normalized_evidence
    if "allow" in (normalized_rights["game"], normalized_rights["pack"]):
        for field in ("holder", "license", "evidence"):
            value = normalized_rights[field]
            if not value:
                raise _invalid(
                    [*rights_path, field], "must be nonempty when a right is allowed"
                )

    normalized_provenance: Doc = {
        "kind": kind,
        "origin": origin,
        "input_hashes": checked_hashes,
        "settings": dict(settings),
        "tools": normalized_tools,
        "rights": normalized_rights,
    }
    for field in ("prompt", "seed", "model", "revision"):
        if field not in provenance:
            continue
        value = provenance[field]
        if field == "seed":
            if isinstance(value, bool) or not isinstance(value, int):
                raise _invalid([*provenance_path, field], "must be an integer")
            normalized_provenance[field] = value
        else:
            text_value = _nonempty_text(value)
            if text_value is None:
                raise _invalid([*provenance_path, field], "must be a nonempty string")
            normalized_provenance[field] = text_value
    if kind == "model":
        for field in ("prompt", "seed", "model", "revision"):
            if field not in normalized_provenance:
                raise _invalid(
                    [*provenance_path, field], "is required for model contributions"
                )

    return {
        "tags": sorted(normalized_tags),
        "pitch_hz": pitch,
        "provenance": normalized_provenance,
        "parents": checked_parents,
    }


def build_record(source_id: str, native: Doc, metadata: Doc) -> Doc:
    """SourceRecord from measurements (`wav_format` result) and normalised metadata; adds `bit_depth` (additive)."""
    source_id = check_source_id(source_id)
    normalized = validate_metadata(metadata)
    try:
        rate = native["rate"]
        channels = native["channels"]
        frames = native["frames"]
        bit_depth = native["bit_depth"]
    except (KeyError, TypeError) as exc:
        raise TideError(
            "INVALID_INPUT",
            "native",
            "missing WAV measurement",
            "Pass the result from wav_format().",
        ) from exc
    if any(
        isinstance(value, bool) or not isinstance(value, int) or value < 1
        for value in (rate, channels)
    ):
        raise TideError(
            "INVALID_INPUT", "native", "rate and channels must be positive integers"
        )
    if isinstance(frames, bool) or not isinstance(frames, int) or frames < 0:
        raise TideError(
            "INVALID_INPUT", "native/frames", "frames must be a nonnegative integer"
        )
    if isinstance(bit_depth, bool) or not isinstance(bit_depth, int) or bit_depth < 1:
        raise TideError(
            "INVALID_INPUT", "native/bit_depth", "bit depth must be a positive integer"
        )
    return {
        "version": 1,
        "source_id": source_id,
        "sample_rate": rate,
        "channels": channels,
        "frames": frames,
        "duration_s": frames / rate,
        "bit_depth": bit_depth,
        **normalized,
    }


def validate_record(record: Doc, *, path: str) -> None:
    """Raise INVALID_DOCUMENT or UNSUPPORTED_VERSION for a malformed sidecar."""
    if not isinstance(record, Mapping):
        raise _document_error(path, [], "sidecar must be an object")
    if "version" not in record:
        raise _document_error(path, ["version"], "missing SourceRecord version")
    version = record["version"]
    if isinstance(version, bool) or not isinstance(version, int) or version != 1:
        raise _document_error(
            path,
            ["version"],
            f"unsupported SourceRecord version {version!r}; supported version is 1",
            version=True,
        )

    required = (
        "source_id",
        "sample_rate",
        "channels",
        "frames",
        "duration_s",
        "tags",
        "pitch_hz",
        "provenance",
        "parents",
    )
    for key in required:
        if key not in record:
            raise _document_error(path, [key], "required SourceRecord field is missing")
    if "bit_depth" in record:
        bit_depth = record["bit_depth"]
        if (
            isinstance(bit_depth, bool)
            or not isinstance(bit_depth, int)
            or bit_depth not in (8, 16, 24, 32, 64)
        ):
            raise _document_error(
                path, ["bit_depth"], "must be a supported sample bit depth"
            )

    source_id = record["source_id"]
    if not isinstance(source_id, str) or SOURCE_ID_PATTERN.fullmatch(source_id) is None:
        raise _document_error(
            path, ["source_id"], "must be a lowercase 64-character SHA-256 id"
        )
    for key in ("sample_rate", "channels"):
        value = record[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise _document_error(path, [key], "must be a positive integer")
    frames = record["frames"]
    if isinstance(frames, bool) or not isinstance(frames, int) or frames < 0:
        raise _document_error(path, ["frames"], "must be a nonnegative integer")
    duration = record["duration_s"]
    try:
        duration_number = float(duration)
    except (OverflowError, TypeError, ValueError):
        duration_number = math.nan
    if (
        isinstance(duration, bool)
        or not isinstance(duration, (int, float))
        or not math.isfinite(duration_number)
        or duration_number < 0
    ):
        raise _document_error(
            path, ["duration_s"], "must be a nonnegative finite number"
        )
    expected_duration = frames / record["sample_rate"]
    if not math.isclose(
        duration_number, expected_duration, rel_tol=1e-9, abs_tol=1e-12
    ):
        raise _document_error(
            path, ["duration_s"], "does not match frames and sample_rate"
        )

    try:
        normalized = validate_metadata(
            {key: record[key] for key in ("tags", "pitch_hz", "provenance", "parents")}
        )
    except TideError as exc:
        pointer: list[object] = []
        if exc.path.startswith("metadata/"):
            pointer.extend(exc.path.removeprefix("metadata").lstrip("/").split("/"))
        raise _document_error(path, pointer, exc.message) from exc
    supplied = {
        key: record[key] for key in ("tags", "pitch_hz", "provenance", "parents")
    }
    if normalized != supplied:
        raise _document_error(path, ["metadata"], "metadata fields are not normalized")


def rights_conflict(existing: Doc, incoming: Doc) -> str | None:
    """JSON pointer of the first differing permission field (`game`, `pack`, `holder`, `license`) or None."""
    existing_provenance = existing.get("provenance", {})
    incoming_provenance = incoming.get("provenance", {})
    existing_rights = (
        existing_provenance.get("rights", {})
        if isinstance(existing_provenance, Mapping)
        else {}
    )
    incoming_rights = (
        incoming_provenance.get("rights", {})
        if isinstance(incoming_provenance, Mapping)
        else {}
    )
    for field in ("game", "pack", "holder", "license"):
        if existing_rights.get(field) != incoming_rights.get(field):
            return f"provenance/rights/{field}"
    return None
