"""Unix socket transport and native take promotion for the local inference worker."""

from __future__ import annotations

import logging
import os
import signal
import socket
import socketserver
import stat
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from threading import Event, Thread
from time import monotonic
from typing import Any

from scipy.signal import resample_poly

from tide import store
from tide.common import SAMPLE_RATE, TideError, write_wav
from tide.worker import protocol
from tide_inference.backend import Backend, Cancelled, GenerationSpec
from tide_inference.catalog import ModelEntry, catalog, validate_request
from tide_inference.jobs import JobQueue
from tide_inference.rights import model_contribution

Doc = dict[str, Any]
_MAX_LINE = 1 << 20


def _remove_stale(path: Path) -> None:
    """Only reclaim an unchanged socket that explicitly refused a connection."""
    try:
        before = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISSOCK(before.st_mode):
        with socket.socket(socket.AF_UNIX) as probe:
            probe.settimeout(1)
            try:
                probe.connect(str(path))
            except ConnectionRefusedError:
                if os.path.samestat(before, path.lstat()):
                    path.unlink()
                    return
    raise TideError(
        "WORKER_UNAVAILABLE",
        "socket",
        "Socket path is in use.",
        "Choose another --socket.",
    )


class WorkerServer:
    """Serve one loaded backend and one generation queue across independent clients."""

    def __init__(
        self,
        backend: Backend,
        socket: Path,
        *,
        attestation: Doc | None = None,
        promote: Callable[..., Doc] | None = None,
        entry: ModelEntry | None = None,
    ) -> None:
        self.backend = backend
        self.socket = Path(socket)
        self._attestation = attestation
        self._promote = promote or store.ingest_audio
        entries = catalog()
        selected = entry or entries.get(backend.model_id)
        if selected is None:
            selected = replace(
                entries["stable-audio-3-medium"],
                model_id=backend.model_id,
                repo=backend.model_id,
            )
        self._entry = replace(selected, revision=backend.revision)
        self._listener: socketserver.ThreadingUnixStreamServer | None = None
        self._stopped = Event()
        self.load_s: float | None = None

    def start(self) -> None:
        """Load once, then accept requests on an owner-only socket."""
        if self._listener is not None:
            return
        if len(
            os.fsencode(self.socket)
        ) > protocol.MAX_SOCKET_PATH_BYTES or "\0" in str(self.socket):
            raise TideError(
                "INVALID_INPUT",
                "socket",
                "Invalid socket path.",
                f"Use a short relative path (<={protocol.MAX_SOCKET_PATH_BYTES} bytes).",
            )
        self.load_s = self.backend.load()
        dispatch = self._handle

        class Handler(socketserver.BaseRequestHandler):
            def handle(self) -> None:
                dispatch(self.request)

        listener = socketserver.ThreadingUnixStreamServer(
            str(self.socket), Handler, bind_and_activate=False
        )
        listener.daemon_threads = True
        try:
            self.socket.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            _remove_stale(self.socket)
            listener.server_bind()
            self._bound = self.socket.lstat()
            self.socket.chmod(0o600)
            listener.server_activate()
        except (OSError, TideError) as exc:
            listener.server_close()
            if isinstance(exc, TideError):
                raise
            raise TideError(
                "IO_ERROR", "socket", str(exc), "Choose a writable local socket path."
            ) from exc
        self._queue = JobQueue(self._generate)
        self._listener = listener
        self._stopped.clear()
        Thread(
            target=listener.serve_forever, args=(0.05,), daemon=True, name="tide-socket"
        ).start()

    def stop(self) -> None:
        """Drain the worker and remove only the socket this instance bound."""
        listener = self._listener
        if listener is None:
            return
        self._listener = None
        listener.shutdown()
        listener.server_close()
        self._queue.close()
        try:
            if os.path.samestat(self._bound, self.socket.lstat()):
                self.socket.unlink()
        except FileNotFoundError:
            pass
        self._stopped.set()

    def serve_forever(self) -> None:
        """Run on the main thread until interrupted or stopped."""
        self.start()
        previous = {
            sig: signal.signal(sig, lambda *_: self._stopped.set())
            for sig in (signal.SIGINT, signal.SIGTERM)
        }
        try:
            self._stopped.wait()
        finally:
            self.stop()
            for sig, handler in previous.items():
                signal.signal(sig, handler)

    def _handle(self, connection: socket.socket) -> None:
        connection.settimeout(10)
        request_id = "invalid"
        try:
            with connection.makefile("rb") as stream:
                line = stream.readline(_MAX_LINE + 1)
            if not line:
                return
            if len(line) > _MAX_LINE or not line.endswith(b"\n"):
                raise TideError(
                    "INVALID_INPUT",
                    "request",
                    "Invalid message framing.",
                    "Send one newline-terminated JSON message of at most 1 MiB.",
                )
            message = protocol.decode(line)
            request_id = message["id"]
            if "op" not in message:
                raise TideError(
                    "INVALID_INPUT",
                    "op",
                    "Expected a request.",
                    "Supply a worker operation.",
                )
            op = message["op"]
            params = protocol.check_params(op, message["params"])
            reply = protocol.success(request_id, self._dispatch(op, params))
        except TideError as exc:
            reply = protocol.failure(request_id, exc.as_dict())
        except OSError:
            return
        except Exception as exc:  # noqa: BLE001 - isolate backend errors at the worker boundary
            error = TideError(
                "CHECK_FAILED",
                "request",
                str(exc).split("\n", 1)[0],
                "Check worker settings.",
            )
            reply = protocol.failure(request_id, error.as_dict())
        try:
            connection.sendall(protocol.encode(reply))
        except OSError:
            pass  # A disconnected client can still poll an accepted job.

    def _dispatch(self, op: str, params: Doc) -> Doc:
        if op == "health":
            return {
                "available": True,
                "reason": "",
                "device": self.backend.device,
                "model": self.backend.model_id,
                "revision": self.backend.revision,
                "warm": True,
                "load_s": self.load_s,
                "queue_depth": self._queue.depth(),
                **self.backend.memory(),
            }
        if op == "cancel":
            return self._queue.cancel(params["job_id"])
        if op == "status":
            return self._queue.status(params["job_id"])
        return self._submit(params)

    def _submit(self, params: Doc) -> Doc:
        submitted = monotonic()
        settings = validate_request(self._entry, params)
        project = Path(params["project"])
        if not project.is_dir():
            raise TideError(
                "INVALID_INPUT",
                "params.project",
                "Project directory missing.",
                "Supply an existing project directory.",
            )
        conditioning = params.get("conditioning_id")
        rate, audio = None, None
        if conditioning:
            try:
                rate, audio = store.read_native(project, conditioning)
            except (TideError, FileNotFoundError) as exc:
                raise TideError(
                    "MISSING_SOURCE",
                    "params.conditioning_id",
                    "Cannot read conditioning audio.",
                    "Choose an intact source from this project.",
                ) from exc
        spec = GenerationSpec(
            params["kind"],
            params["prompt"],
            params["seed"],
            params["duration_s"],
            settings,
            rate,
            audio,
        )
        return self._queue.submit(
            {
                "project": project,
                "spec": spec,
                "submitted": submitted,
                "parents": [conditioning] if conditioning else [],
                "tags": params.get("tags", []),
            }
        )

    def _generate(
        self,
        job_id: str,
        params: Doc,
        progress: Callable[[float, str], None],
        cancelled: Callable[[], bool],
    ) -> Doc:
        project: Path = params["project"]
        spec: GenerationSpec = params["spec"]
        result = self.backend.generate(spec, progress, cancelled)
        if cancelled():
            raise Cancelled()
        provenance = model_contribution(
            self._entry,
            spec,
            {**result.settings, "device": self.backend.device},
            self.backend.tool_versions(),
            params["parents"],
            self._attestation,
        )
        metadata = {
            "tags": params["tags"],
            "parents": params["parents"],
            "pitch_hz": None,
            "provenance": provenance,
        }
        previews = project / ".tide" / "previews"
        staging = previews / f".{job_id}.wav"
        try:
            write_wav(
                staging, resample_poly(result.audio, SAMPLE_RATE, result.rate, axis=0)
            )
            self._queue.begin_commit(job_id)
            record = self._promote(project, result.rate, result.audio, metadata)
            source_id = record["source_id"]
            preview = previews / f"{source_id}.wav"
            try:
                staging.replace(preview)
                preview_path = str(preview)
            except OSError:
                # The immutable source is committed. A disposable cache miss cannot undo it.
                logging.getLogger(__name__).warning(
                    "Cannot publish preview for %s", source_id
                )
                preview_path = None
        finally:
            try:
                staging.unlink(missing_ok=True)
            except OSError:
                # A cache I/O failure must not obscure the outcome of promotion.
                logging.getLogger(__name__).warning(
                    "Cannot remove staged preview for %s", job_id
                )
        return {
            "source_id": source_id,
            "record": str(project / "sources" / f"{source_id}.json"),
            "preview": preview_path,
            "elapsed_s": monotonic() - params["submitted"],
            "inference_s": result.inference_s,
            "warm": result.warm,
            "peak_vram_mb": result.peak_vram_mb,
        }
