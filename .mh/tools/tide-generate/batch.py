"""Generate several takes in a Godot game's Tide project with one CUDA worker."""

from __future__ import annotations

import argparse
import json
import math
import os
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import FrameType
from typing import Any, NoReturn

Doc = dict[str, Any]
DEFAULT_MODEL = "stable-audio-3-small-sfx-base"


def seconds(value: str) -> float:
    """Parse a finite, positive timeout."""
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("expected a finite, positive number")
    return number


def reject_constant(value: str) -> NoReturn:
    raise ValueError(f"invalid JSON number {value}")


def read_takes(path: Path, project: Path) -> list[Doc]:
    """Validate the batch structure before starting the model."""
    from tide.common import TideError
    from tide.worker.protocol import check_params

    rows = json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)
    if not isinstance(rows, list) or not rows:
        raise ValueError("batch must be a non-empty JSON array of takes")
    takes = []
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict) or "project" in row:
            raise ValueError(f"take {index} must be an object without a project key")
        try:
            take = check_params("submit", {**row, "project": str(project)})
            # Strict encoding also catches overflows such as 1e999 in nested settings.
            json.dumps(take, allow_nan=False)
        except (TideError, ValueError) as exc:
            raise ValueError(f"take {index}: {exc}") from exc
        takes.append(take)
    return takes


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument(
        "--project", type=Path, required=True, help="Tide project directory"
    )
    cli.add_argument("--batch", type=Path, required=True, help="JSON array of takes")
    cli.add_argument("--model", default=DEFAULT_MODEL, help=f"default: {DEFAULT_MODEL}")
    cli.add_argument(
        "--precision",
        choices=("fp16", "fp32"),
        help="CUDA precision (worker default: fp16)",
    )
    cli.add_argument(
        "--checkout", type=Path, help="AI-sound checkout for inference/serve.sh"
    )
    cli.add_argument("--attestation", type=Path, help="optional owner rights document")
    cli.add_argument(
        "--startup-timeout", type=seconds, default=300, help="seconds (default: 300)"
    )
    cli.add_argument(
        "--take-timeout", type=seconds, default=600, help="seconds (default: 600)"
    )
    return cli


def worker_command(args: argparse.Namespace, data: Path) -> tuple[list[str], Doc]:
    checkout = args.checkout
    if checkout is None:
        # run.sh selects a specific installation before executing this interpreter.
        install = Path(sys.executable).parent.parent.parent
        recorded = (install / "checkout").read_text(encoding="utf-8").removesuffix("\n")
        if not recorded:
            raise ValueError("pass --checkout when Tide was installed from a wheel")
        checkout = Path(recorded)
    checkout = checkout.resolve()
    serve = checkout / "inference" / "serve.sh"
    if not os.access(serve, os.X_OK):
        raise ValueError(f"cannot execute {serve}; supply an AI-sound --checkout")
    home = Path(
        os.environ.get("TIDE_INFERENCE_HOME") or data / "tide-inference"
    ).resolve()
    if not os.access(home / "venv/bin/python", os.X_OK):
        raise ValueError(f"missing {home}/venv/bin/python; set TIDE_INFERENCE_HOME")
    command = [str(serve), "--model", args.model, "--device", "cuda"]
    if args.precision:
        command.extend(["--precision", args.precision])
    if args.attestation:
        command.extend(["--attestation", str(args.attestation.resolve(strict=True))])
    # The prepared venv may refer to another checkout through an editable install.
    return command, {
        **os.environ,
        "TIDE_INFERENCE_HOME": str(home),
        "PYTHONPATH": str(checkout),
    }


def ready(
    worker: subprocess.Popen[bytes], socket: str, model: str, timeout: float
) -> Doc:
    from tide.common import TideError
    from tide.worker import request

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if worker.poll() is not None:
            raise RuntimeError(
                f"worker exited during startup ({worker.returncode}); see stderr"
            )
        try:
            health = request("health", {}, socket=socket, timeout_s=0.5)
        except TideError as exc:
            if exc.code != "WORKER_UNAVAILABLE":
                raise
            time.sleep(0.1)
            continue
        if (health["model"], health["device"]) != (model, "cuda"):
            raise RuntimeError("worker reported an unexpected model or device")
        return health
    raise TimeoutError(f"worker did not become ready within {timeout:g}s")


@contextmanager
def worker_session(
    command: list[str], env: Doc, directory: Path
) -> Iterator[tuple[subprocess.Popen[bytes], str, int]]:
    """Own a private socket and stop the worker on every exit path."""
    with tempfile.TemporaryDirectory(prefix="batch-", dir=directory) as session:
        # A short fd path lets both processes reach the socket in deep tool-data
        # directories, even though serve.sh changes its working directory.
        fd = os.open(session, os.O_RDONLY | os.O_DIRECTORY)
        socket = f"/proc/self/fd/{fd}/worker.sock"
        try:
            with subprocess.Popen(
                [*command, "--socket", socket],
                env=env,
                stdout=sys.stderr,
                pass_fds=(fd,),
                start_new_session=True,
            ) as worker:
                try:
                    yield worker, socket, fd
                finally:
                    if worker.poll() is None:
                        worker.terminate()
                        try:
                            worker.wait(timeout=20)
                        except subprocess.TimeoutExpired:
                            worker.kill()
                            worker.wait()
                            raise RuntimeError(
                                "worker did not stop after SIGTERM"
                            ) from None
        finally:
            os.close(fd)


def tide(operation: str, arguments: Doc, *, env: Doc, fd: int, deadline: float) -> Doc:
    """Invoke the installed Tide CLI and unwrap its operation envelope."""
    from tide.common import TideError

    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("take timed out")
    try:
        process = subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "tide",
                operation,
                "--json",
                json.dumps(arguments),
            ],
            env=env,
            pass_fds=(fd,),
            stdout=subprocess.PIPE,
            text=True,
            check=False,
            timeout=remaining,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError("take timed out") from exc
    try:
        envelope = json.loads(process.stdout)
    except ValueError as exc:
        raise RuntimeError(
            f"Tide {operation} did not print an envelope (exit {process.returncode})"
        ) from exc
    if not envelope["ok"]:
        raise TideError(**envelope["error"])
    return envelope["result"]


def run_takes(
    takes: list[Doc], results: list[Doc], env: Doc, fd: int, timeout: float
) -> None:
    from tide.common import TideError
    from tide.worker.protocol import TERMINAL_STATES

    for index, take in enumerate(takes, start=1):
        result = {"take": index, "seed": take["seed"]}
        results.append(result)
        deadline = time.monotonic() + timeout
        try:
            job = tide("generate", take, env=env, fd=fd, deadline=deadline)
            job_id = result["job_id"] = job["job_id"]
            while job["state"] not in TERMINAL_STATES:
                time.sleep(max(0, min(0.25, deadline - time.monotonic())))
                job = tide(
                    "job",
                    {"job_id": job_id, "action": "status"},
                    env=env,
                    fd=fd,
                    deadline=deadline,
                )
            result.update(job)
            if job["state"] == "succeeded":
                result["native_path"] = str(Path(job["record"]).with_suffix(".wav"))
        except TideError as exc:
            result.update(state="failed", error=exc.as_dict())
            if exc.code == "WORKER_UNAVAILABLE":
                raise
        except TimeoutError as exc:
            result.update(state="timed_out", error={"message": str(exc)})
            raise


class Interrupted(Exception):
    """An INT or TERM received by the batch controller."""

    def __init__(self, signum: int) -> None:
        super().__init__(signal.Signals(signum).name)
        self.signum = signum


def interrupt(signum: int, _frame: FrameType | None) -> NoReturn:
    # Keep a second signal from interrupting the worker cleanup.
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, signal.SIG_IGN)
    raise Interrupted(signum)


def main() -> int:
    cli = parser()
    args = cli.parse_args()
    from tide.common import TideError

    project = args.project.resolve()
    data = Path(os.environ["MH_TOOL_DATA"]).resolve()
    try:
        if not project.is_dir():
            raise ValueError(f"project directory does not exist: {project}")
        takes = read_takes(args.batch, project)
        command, env = worker_command(args, data)
    except (OSError, ValueError) as exc:
        cli.error(str(exc))

    report: Doc = {
        "ok": False,
        "model": args.model,
        "project": str(project),
        "takes": [],
    }
    exit_code = 1
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, interrupt)
    directory = data / "tide-generate"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with worker_session(command, env, directory) as (worker, socket, fd):
            health = ready(worker, socket, args.model, args.startup_timeout)
            report.update(load_s=health["load_s"], revision=health["revision"])
            run_takes(
                takes,
                report["takes"],
                {**env, "TIDE_WORKER_SOCKET": socket},
                fd,
                args.take_timeout,
            )
        report["ok"] = all(row["state"] == "succeeded" for row in report["takes"])
        exit_code = 0 if report["ok"] else 1
    except Interrupted as exc:
        report["error"] = str(exc)
        exit_code = 128 + exc.signum
    except (OSError, RuntimeError, TideError) as exc:
        report["error"] = str(exc)
    print(json.dumps(report, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
