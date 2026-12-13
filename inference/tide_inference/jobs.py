"""Job table and the single generation worker thread (pure Python, backend injected)."""

from __future__ import annotations

from typing import Any, Callable

Doc = dict[str, Any]


class JobQueue:
    """One active generation at a time, FIFO queue, thread-safe, idempotent terminal calls.

    `run_job(job_id, params, progress, cancelled) -> Doc` does the real work (generate and promote) and returns the final
    job fields; it raises Cancelled or TideError. States and fields follow worker.v1.
    """

    def __init__(self, run_job: Callable[..., Doc]) -> None:
        raise NotImplementedError

    def submit(self, params: Doc) -> Doc: ...
    def status(self, job_id: str) -> Doc: ...
    def cancel(self, job_id: str) -> Doc: ...
    def depth(self) -> int: ...
    def close(self) -> None: ...
