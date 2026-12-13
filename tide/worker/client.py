"""Connect to the worker socket, send one request, return the unwrapped result or raise the typed error."""

from __future__ import annotations

from typing import Any

Doc = dict[str, Any]


def request(op: str, params: Doc, *, timeout_s: float = 30.0, socket: str | None = None) -> Doc:
    """One round trip. A missing socket raises WORKER_UNAVAILABLE with the start command in `hint`.
    A failure reply raises `TideError` carrying the server's code, path, message and hint. Never starts the worker."""
    raise NotImplementedError
