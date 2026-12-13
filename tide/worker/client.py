"""Connect to the worker socket and unwrap one worker.v1 request/reply."""

from __future__ import annotations

import math
import socket as socketlib
import time
import uuid
from pathlib import Path
from typing import NoReturn

from tide.worker.protocol import Doc, decode, encode, socket_path

_START_HINT = "inference/serve.sh --model <id>"
_MAX_REPLY_BYTES = 1024 * 1024


def _raise_error(code: str, path: str, message: str, hint: str = "") -> NoReturn:
    from tide.common.errors import TideError

    raise TideError(code=code, path=path, message=message, hint=hint)


def _unavailable(path: Path, message: str) -> NoReturn:
    _raise_error(
        "WORKER_UNAVAILABLE",
        str(path),
        f"{message} (worker socket: {path})",
        _START_HINT,
    )


def _read_line(connection: socketlib.socket, deadline: float, path: Path) -> bytes:
    response = bytearray()
    while True:
        newline = response.find(b"\n")
        if newline >= 0:
            if newline + 1 > _MAX_REPLY_BYTES:
                _raise_error(
                    "INVALID_INPUT", str(path), "Worker reply exceeds the 1 MiB limit."
                )
            return bytes(response[: newline + 1])
        if len(response) >= _MAX_REPLY_BYTES:
            _raise_error(
                "INVALID_INPUT", str(path), "Worker reply exceeds the 1 MiB limit."
            )
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("worker reply timed out")
        connection.settimeout(remaining)
        chunk = connection.recv(min(4096, _MAX_REPLY_BYTES - len(response)))
        if not chunk:
            _unavailable(
                path, "Worker closed the connection before sending a complete reply"
            )
        response.extend(chunk)


def request(
    op: str, params: Doc, *, timeout_s: float = 30.0, socket: str | None = None
) -> Doc:
    """Make one bounded socket round trip without launching the worker."""
    if not isinstance(op, str):
        _raise_error("INVALID_INPUT", "op", "Operation must be a string.")
    if not isinstance(params, dict):
        _raise_error("INVALID_INPUT", "params", "Operation params must be an object.")
    if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)):
        _raise_error(
            "INVALID_INPUT", "timeout_s", "Timeout must be a finite positive number."
        )
    try:
        valid_timeout = math.isfinite(timeout_s) and timeout_s > 0
    except (OverflowError, TypeError):
        valid_timeout = False
    if not valid_timeout:
        _raise_error(
            "INVALID_INPUT", "timeout_s", "Timeout must be a finite positive number."
        )

    path = (
        socket_path({"TIDE_WORKER_SOCKET": socket})
        if socket is not None
        else socket_path()
    )
    request_id = uuid.uuid4().hex
    try:
        payload = encode({"version": 1, "id": request_id, "op": op, "params": params})
    except (TypeError, ValueError, OverflowError) as exc:
        _raise_error(
            "INVALID_INPUT", "params", f"Request cannot be encoded as JSON: {exc}"
        )

    deadline = time.monotonic() + float(timeout_s)
    try:
        with socketlib.socket(socketlib.AF_UNIX, socketlib.SOCK_STREAM) as connection:
            connection.settimeout(float(timeout_s))
            connection.connect(str(path))
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("worker request timed out")
            connection.settimeout(remaining)
            connection.sendall(payload)
            line = _read_line(connection, deadline, path)
    except TimeoutError as exc:
        _unavailable(path, f"Worker request timed out: {exc or 'timed out'}")
    except OSError as exc:
        _unavailable(path, f"Could not communicate with the worker: {exc}")

    response = decode(line)
    if response["id"] != request_id:
        _raise_error(
            "INVALID_INPUT", "id", "Worker reply id does not match the request."
        )
    if response["ok"]:
        return response["result"]

    error = response["error"]
    from tide.common.errors import TideError

    raise TideError(
        code=error["code"],
        path=error["path"],
        message=error["message"],
        hint=error.get("hint", ""),
    )
