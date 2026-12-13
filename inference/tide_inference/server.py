"""Unix-socket server: one JSON line per connection, dispatching health, submit, status and cancel."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from tide_inference.backend import Backend

Doc = dict[str, Any]


class WorkerServer:
    """Owns the socket, a JobQueue and the promotion path.

    `promote(project, rate, audio, metadata) -> record` defaults to `tide.store.ingest_audio`. Construction does not load the
    model; `start()` loads it (recording load time), binds an owner-only socket and serves in background threads;
    `stop()` closes the socket and queue. `serve_forever()` blocks until SIGINT/SIGTERM then stops.
    """

    def __init__(self, backend: Backend, socket: Path, *, attestation: Doc | None = None,
                 promote: Callable[..., Doc] | None = None) -> None:
        raise NotImplementedError

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def serve_forever(self) -> None: ...
