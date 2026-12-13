"""Handle worker jobs, audition artifacts and bank checks."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from importlib import import_module
from pathlib import Path
from typing import Any

from tide.common import TideError
from tide.ops.backends import library

WORKER_HINT = "start the worker: see docs/sources.md; CPU builds work without it"
CHECK_HINT = "Inspect the report and diagnostics, then correct the measured issues."


def _worker_request(operation: str, params: dict[str, Any]) -> dict[str, Any]:
    try:
        worker = library("worker")
    except TideError as error:
        if error.code == "INTERNAL_ERROR":
            raise TideError(
                "WORKER_UNAVAILABLE", error.path, error.message, WORKER_HINT
            ) from error
        raise
    try:
        return worker.request(operation, params)
    except TideError as error:
        if error.code == "WORKER_UNAVAILABLE":
            raise TideError(
                error.code, error.path, error.message, WORKER_HINT
            ) from error
        raise
    except OSError as error:
        raise TideError(
            "WORKER_UNAVAILABLE",
            str(error.filename or ""),
            str(error),
            WORKER_HINT,
        ) from error


def generate(args: dict[str, Any]) -> dict[str, Any]:
    """Submit generation to the worker without a CPU or model fallback."""
    params: dict[str, Any] = {
        "project": str(args["project"]),
        "kind": args["kind"],
        "prompt": args["prompt"],
        "seed": args["seed"],
        "duration_s": args["duration_s"],
    }
    for name in ("tags", "conditioning_id", "settings"):
        if name in args:
            params[name] = args[name]
    return _worker_request("submit", params)


def job(args: dict[str, Any]) -> dict[str, Any]:
    """Read or cancel a worker job by ID."""
    return _worker_request(args["action"], {"job_id": args["job_id"]})


def audition(args: dict[str, Any]) -> dict[str, Any]:
    """Compare a bank and materialize diagnostics and notes without serving them."""
    compared = library("core").compare(
        args["bank"], args["out"], trace=args.get("trace")
    )
    review = Path(compared["review"]).resolve()
    metrics = Path(compared["metrics"]).resolve()

    diagnostics = import_module("tide.review.diagnostics").write_diagnostics(
        review, review.parent
    )
    notes = import_module("tide.review.notes").ensure_notes(review)
    return {
        "review": review,
        "metrics": metrics,
        "diagnostics": diagnostics,
        "notes": notes,
        "serve_command": f"python -m tide serve --review {review}",
    }


def _first_issue(issues: object) -> tuple[int, str]:
    if not isinstance(issues, list) or not issues:
        return 0, "check failed"
    first = issues[0]
    message = first.get("message") if isinstance(first, Mapping) else first
    return len(issues), " ".join(str(message or "check failed").splitlines())


def check(args: dict[str, Any]) -> dict[str, Any]:
    """Run checks and optionally verify that an export is valid for a use."""
    review = args.get("review")
    if review is None:
        default_review = args["out"] / "review" / "review.json"
        if default_review.is_file():
            review = default_review

    checks = import_module("tide.review.checks")
    result = checks.run_checks(
        bank=args["bank"],
        out=args["out"],
        review=review,
        engine=args.get("engine"),
    )
    if args.get("use") is not None:
        result = dict(result)
        result["release"] = library("release").verify_export(args["bank"], args["use"])

    if not result.get("passed", False):
        count, message = _first_issue(result.get("issues", []))
        report = Path(result["report"]).resolve()
        raise TideError(
            "CHECK_FAILED",
            str(report),
            f"{count} measured issue(s): {message}",
            CHECK_HINT,
        )
    return result


HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "generate": generate,
    "job": job,
    "audition": audition,
    "check": check,
}
