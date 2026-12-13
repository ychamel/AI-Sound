"""Wire protocol v1 shared by the client and the isolated server: framing, replies, request validation."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

Doc = dict[str, Any]

VERSION = 1
OPS = ("health", "submit", "status", "cancel")
KINDS = ("ingredient", "texture", "music")
TERMINAL_STATES = ("cancelled", "succeeded", "failed")
MAX_SEED = 2**32 - 1


def socket_path(env: dict[str, str] | None = None) -> Path:
    """`$TIDE_WORKER_SOCKET`, else `$XDG_RUNTIME_DIR/tide-worker.sock`, else owner-only `<tempdir>/tide-worker-<uid>/worker.sock`."""
    raise NotImplementedError


def encode(message: Doc) -> bytes:
    """Compact UTF-8 JSON plus a newline."""
    raise NotImplementedError


def decode(line: bytes) -> Doc:
    """Parse one request or reply line; raise INVALID_INPUT on malformed JSON, wrong version or missing `id`/`op`."""
    raise NotImplementedError


def success(request_id: str, result: Doc) -> Doc:
    raise NotImplementedError


def failure(request_id: str, error: Doc) -> Doc:
    """`error` is a `TideError.as_dict()`."""
    raise NotImplementedError


def check_params(op: str, params: Doc) -> Doc:
    """Structural validation of `params` for `op` (types, absolute `project`, `kind` in KINDS, finite positive `duration_s`,
    integer `seed` in [0, MAX_SEED], 64-hex `conditioning_id`, string `tags`, object `settings`). Unknown keys are rejected.
    Model-specific limits are checked server-side. Raises INVALID_INPUT with path `params.<name>`."""
    raise NotImplementedError
