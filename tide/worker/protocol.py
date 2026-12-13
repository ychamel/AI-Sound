"""Wire protocol v1 shared by the client and isolated server."""

from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from typing import Any, NoReturn

Doc = dict[str, Any]

VERSION = 1
OPS = ("health", "submit", "status", "cancel")
KINDS = ("ingredient", "texture", "music")
TERMINAL_STATES = ("cancelled", "succeeded", "failed")
MAX_SEED = 2**32 - 1
MAX_SOCKET_PATH_BYTES = 100
_SOURCE_ID = re.compile(r"^[0-9a-fA-F]{64}$")


def _raise_error(code: str, path: str, message: str, hint: str = "") -> NoReturn:
    # Keep importing the shared error type off the protocol module's import path.
    from tide.common.errors import TideError

    raise TideError(code=code, path=path, message=message, hint=hint)


def _socket_path(value: str, path: str = "TIDE_WORKER_SOCKET") -> Path:
    if not isinstance(value, str) or not value:
        _raise_error("INVALID_INPUT", path, "Socket path must be a non-empty string.")
    try:
        path_length = len(os.fsencode(value))
    except (TypeError, UnicodeError):
        _raise_error(
            "INVALID_INPUT", path, "Socket path cannot be encoded for the filesystem."
        )
    if path_length > MAX_SOCKET_PATH_BYTES:
        _raise_error(
            "INVALID_INPUT",
            path,
            f"Socket path is {path_length} bytes; AF_UNIX paths are limited to {MAX_SOCKET_PATH_BYTES} bytes.",
            "Use a shorter or relative path; AF_UNIX socket paths are limited to 100 bytes.",
        )
    return Path(value)


def socket_path(env: dict[str, str] | None = None) -> Path:
    """Choose the configured worker socket without creating its parent directory."""
    values = os.environ if env is None else env
    if "TIDE_WORKER_SOCKET" in values:
        return _socket_path(values["TIDE_WORKER_SOCKET"])

    runtime_dir = values.get("XDG_RUNTIME_DIR")
    if runtime_dir:
        candidate = Path(runtime_dir) / "tide-worker.sock"
        try:
            if len(os.fsencode(candidate)) <= MAX_SOCKET_PATH_BYTES:
                return candidate
        except (TypeError, UnicodeError):
            pass

    return Path(".tide") / "worker.sock"


def encode(message: Doc) -> bytes:
    """Serialize one compact UTF-8 JSON message terminated by a newline."""
    return (
        json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        + "\n"
    ).encode("utf-8")


def _invalid_json_constant(value: str) -> NoReturn:
    raise ValueError(f"non-finite JSON number {value}")


def _invalid(path: str, message: str) -> NoReturn:
    _raise_error("INVALID_INPUT", path, message)


def decode(line: bytes) -> Doc:
    """Parse a protocol request or reply, checking the versioned envelope."""
    if not isinstance(line, bytes):
        _invalid("message", "Protocol message must be bytes.")
    try:
        message = json.loads(
            line.decode("utf-8"), parse_constant=_invalid_json_constant
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        _invalid("message", f"Malformed JSON protocol message: {exc}")

    if not isinstance(message, dict):
        _invalid("message", "Protocol message must be a JSON object.")
    if "version" not in message:
        _invalid("version", "Protocol message is missing version.")
    version = message["version"]
    if isinstance(version, bool) or not isinstance(version, int):
        _invalid("version", "Protocol version must be an integer.")
    if version != VERSION:
        _raise_error(
            "UNSUPPORTED_VERSION",
            "version",
            f"Unsupported worker protocol version {version}; supported version is 1.",
        )

    if "id" not in message:
        _invalid("id", "Protocol message is missing id.")
    request_id = message["id"]
    if not isinstance(request_id, str) or not request_id.strip():
        _invalid("id", "Protocol message id must be a non-empty string.")

    is_request = "op" in message
    is_reply = "ok" in message
    if is_request == is_reply:
        _invalid(
            "op", "Protocol message must contain either a request op or a reply status."
        )

    if is_request:
        if not isinstance(message["op"], str) or not message["op"]:
            _invalid("op", "Request op must be a non-empty string.")
        if not isinstance(message.get("params"), dict):
            _invalid("params", "Request params must be a JSON object.")
    else:
        if not isinstance(message["ok"], bool):
            _invalid("ok", "Reply ok must be a boolean.")
        if message["ok"]:
            if not isinstance(message.get("result"), dict):
                _invalid("result", "Successful reply result must be a JSON object.")
        else:
            error = message.get("error")
            if not isinstance(error, dict):
                _invalid("error", "Failed reply error must be a JSON object.")
            for field in ("code", "path", "message"):
                if not isinstance(error.get(field), str):
                    _invalid(
                        f"error.{field}",
                        f"Failed reply error is missing string {field}.",
                    )
            if "hint" in error and not isinstance(error["hint"], str):
                _invalid("error.hint", "Failed reply hint must be a string.")

    return message


def success(request_id: str, result: Doc) -> Doc:
    """Build a successful worker.v1 reply."""
    return {"version": VERSION, "id": request_id, "ok": True, "result": result}


def failure(request_id: str, error: Doc) -> Doc:
    """Build a failed worker.v1 reply from `TideError.as_dict()`."""
    return {"version": VERSION, "id": request_id, "ok": False, "error": error}


def _reject_unknown(params: Doc, allowed: set[str]) -> None:
    unknown = sorted(set(params) - allowed, key=str)
    if unknown:
        name = str(unknown[0])
        _invalid(f"params.{name}", f"Unknown parameter {name!r}.")


def check_params(op: str, params: Doc) -> Doc:
    """Validate the structural fields of a worker.v1 request and return them unchanged."""
    if not isinstance(op, str):
        _invalid("op", "Operation must be a string.")
    if not isinstance(params, dict):
        _invalid("params", "Operation params must be an object.")

    if op == "health":
        _reject_unknown(params, set())
        return params

    if op == "submit":
        allowed = {
            "project",
            "kind",
            "prompt",
            "seed",
            "duration_s",
            "tags",
            "conditioning_id",
            "settings",
        }
        _reject_unknown(params, allowed)
        required = ("project", "kind", "prompt", "seed", "duration_s")
        for name in required:
            if name not in params:
                _invalid(f"params.{name}", f"Missing required parameter {name}.")

        project = params["project"]
        if not isinstance(project, str) or not Path(project).is_absolute():
            _invalid("params.project", "Project must be an absolute path.")
        kind = params["kind"]
        if not isinstance(kind, str) or kind not in KINDS:
            _invalid("params.kind", f"Kind must be one of: {', '.join(KINDS)}.")
        prompt = params["prompt"]
        if not isinstance(prompt, str) or not prompt.strip():
            _invalid("params.prompt", "Prompt must be a non-empty string.")
        seed = params["seed"]
        if (
            isinstance(seed, bool)
            or not isinstance(seed, int)
            or not 0 <= seed <= MAX_SEED
        ):
            _invalid(
                "params.seed", f"Seed must be an integer from 0 through {MAX_SEED}."
            )
        duration = params["duration_s"]
        if isinstance(duration, bool) or not isinstance(duration, (int, float)):
            _invalid("params.duration_s", "Duration must be a finite positive number.")
        try:
            finite_duration = math.isfinite(duration)
        except (OverflowError, TypeError):
            finite_duration = False
        if not finite_duration or duration <= 0:
            _invalid("params.duration_s", "Duration must be a finite positive number.")

        if "tags" in params:
            tags = params["tags"]
            if not isinstance(tags, list) or any(
                not isinstance(tag, str) or not tag.strip() for tag in tags
            ):
                _invalid("params.tags", "Tags must be a list of non-empty strings.")
        if "conditioning_id" in params:
            conditioning_id = params["conditioning_id"]
            if not isinstance(conditioning_id, str) or not _SOURCE_ID.fullmatch(
                conditioning_id
            ):
                _invalid(
                    "params.conditioning_id",
                    "Conditioning id must be a 64-character hexadecimal source id.",
                )
        if "settings" in params and not isinstance(params["settings"], dict):
            _invalid("params.settings", "Settings must be an object.")
        return params

    if op in ("status", "cancel"):
        _reject_unknown(params, {"job_id"})
        job_id = params.get("job_id")
        if not isinstance(job_id, str) or not job_id.strip():
            _invalid("params.job_id", "Job id must be a non-empty string.")
        return params

    _raise_error("INVALID_INPUT", "op", f"Unknown worker operation {op!r}.")
