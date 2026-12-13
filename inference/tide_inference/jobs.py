"""A single generation thread with FIFO admission and a bounded history."""

from __future__ import annotations

from collections import OrderedDict, deque
from collections.abc import Callable
from secrets import token_hex
from threading import Condition, Thread
from typing import Any

from tide.common import TideError

from tide_inference.backend import Cancelled

Doc = dict[str, Any]


class JobQueue:
    """Serialize generation and synchronize cancellation with irreversible promotion."""

    def __init__(self, run_job: Callable[..., Doc]) -> None:
        self._run_job = run_job
        self._changed = Condition()
        self._jobs: dict[str, Doc] = {}
        self._pending: OrderedDict[str, Doc] = OrderedDict()
        self._history: deque[str] = deque()
        self._active: str | None = None
        self._committing = False
        self._closed = False
        self._thread = Thread(target=self._work, name="tide-generation", daemon=True)
        self._thread.start()

    def submit(self, params: Doc) -> Doc:
        """Enqueue a generation and return its initial snapshot."""
        with self._changed:
            if self._closed:
                raise TideError(
                    "WORKER_UNAVAILABLE",
                    "submit",
                    "Worker stopping.",
                    "Start another worker.",
                )
            job_id = "j_" + token_hex(6)
            self._pending[job_id] = params
            job = self._jobs[job_id] = {
                "job_id": job_id,
                "state": "queued",
                "stage": "queued",
                "progress": 0.0,
            }
            self._changed.notify()
            return {**job, "queue_position": len(self._pending)}

    def _lookup(self, job_id: str) -> Doc:
        if job_id not in self._jobs:
            raise TideError(
                "JOB_NOT_FOUND",
                "params.job_id",
                "Unknown or expired job.",
                "Use a recent job ID from this worker.",
            )
        return self._jobs[job_id]

    def status(self, job_id: str) -> Doc:
        """Snapshot public fields only, with a live one-based queue position."""
        with self._changed:
            job = self._lookup(job_id).copy()
            if job_id in self._pending:
                job["queue_position"] = list(self._pending).index(job_id) + 1
            return job

    def cancel(self, job_id: str) -> Doc:
        """Cancel queued work immediately or signal a running backend."""
        with self._changed:
            job = self._lookup(job_id)
            if job_id in self._pending:
                del self._pending[job_id]
                self._finish(job, "cancelled")
            elif self._active == job_id and not self._committing:
                job.update(state="cancelling", stage="cancelling")
            return job.copy()

    def begin_commit(self, job_id: str) -> None:
        """Atomically reject a prior cancel or make subsequent cancels no-ops."""
        with self._changed:
            job = self._lookup(job_id)
            if self._active != job_id or job["state"] != "running":
                raise Cancelled()
            self._committing = True
            job["stage"] = "promoting"

    def depth(self) -> int:
        """Count pending and active work."""
        with self._changed:
            return len(self._pending) + int(self._active is not None)

    def close(self) -> None:
        """Stop admission, cancel outstanding work and drain any promotion."""
        with self._changed:
            self._closed = True
            for job_id in list(self._pending):
                self.cancel(job_id)
            if self._active:
                self.cancel(self._active)
            self._changed.notify_all()
        self._thread.join()

    def _finish(self, job: Doc, state: str) -> None:
        job.update(state=state, stage=state)
        self._history.append(job["job_id"])
        if len(self._history) > 500:
            del self._jobs[self._history.popleft()]

    def _work(self) -> None:
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._closed or bool(self._pending))
                if self._closed:
                    return
                job_id, params = self._pending.popitem(last=False)
                self._active = job_id
                self._committing = False
                job = self._jobs[job_id]
                job.update(state="running", stage="generating")
            self._execute(job, params)
            del params  # release conditioning buffers while idle

    def _execute(self, job: Doc, params: Doc) -> None:
        def cancelled() -> bool:
            with self._changed:
                return job["state"] == "cancelling"

        def progress(fraction: float, stage: str) -> None:
            with self._changed:
                if job["state"] == "running" and not self._committing:
                    job.update(progress=min(1.0, max(0.0, fraction)), stage=stage)

        try:
            fields = self._run_job(job["job_id"], params, progress, cancelled)
            state = "succeeded"
        except Cancelled:
            fields, state = {}, "cancelled"
        except TideError as exc:
            fields, state = {"error": exc.as_dict()}, "failed"
        except Exception as exc:  # noqa: BLE001 - isolate backend errors at the worker boundary
            message = str(exc).split("\n", 1)[0] or type(exc).__name__
            error = TideError(
                "CHECK_FAILED",
                "generation",
                message,
                "Check the backend and generation settings.",
            )
            fields, state = {"error": error.as_dict()}, "failed"

        with self._changed:
            if cancelled():
                state = "cancelled"
            else:
                job.update(fields)
                if state == "succeeded":
                    job["progress"] = 1.0
            self._finish(job, state)
            self._active = None
