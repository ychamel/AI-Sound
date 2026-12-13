"""Offline, opt-in acceptance measurements for the local Stable Audio worker."""

import argparse
import json
import math
import os
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np

from tide.common import TideError
from tide.store import read_native, record
from tide.worker import request
from tide.worker.probe import device_probe
from tide_inference.catalog import ModelEntry, catalog
from tide_inference.rights import load_attestation

Doc = dict[str, Any]
ROOT = Path(__file__).resolve().parents[2]
CASES = {
    "ingredient": (1.5, "One dry wooden block impact, close microphone, no reverb"),
    "texture": (20, "Continuous gentle surf washing across a pebble beach, no music"),
    "music": (
        30,
        "Instrumental piano and soft strings, slow flowing melody, no vocals",
    ),
}


def _available(home: Path, entry: ModelEntry) -> bool:
    marker = home / "models" / entry.model_id / "revision.json"
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (
        isinstance(data, dict)
        and data.get("revision") == entry.revision
        and data.get("repo", entry.repo) == entry.repo
    )


def _models(home: Path) -> dict[str, ModelEntry]:
    entries = catalog()
    selected = os.environ.get("TIDE_REAL_MODELS")
    if selected:
        names = [name.strip() for name in selected.split(",")]
    else:
        names = []
        for family in ("sfx", "music"):
            name = f"stable-audio-3-small-{family}"
            if not _available(home, entries[name]):
                name += "-base"
            names.append(name)
    plan: dict[str, ModelEntry] = {}
    for name in names:
        if name not in entries:
            raise ValueError(f"Unknown model {name}. Select a catalog id.")
        for kind in entries[name].kinds:
            plan.setdefault(kind, entries[name])
    if not selected and (missing := CASES.keys() - plan.keys()):
        raise ValueError(f"Add models supporting {sorted(missing)}")
    return plan


@contextmanager
def _worker(
    home: Path, entry: ModelEntry, device: str, owner: Path | None
) -> Iterator[tuple[str, float]]:
    # Both processes share cwd so the Unix socket stays short even in deep worktrees.
    socket = Path("build") / f"accept-{uuid4().hex}.sock"
    command = [
        str(home / "venv/bin/python"),
        "-m",
        "tide_inference.serve",
        "--model",
        entry.model_id,
        "--device",
        device,
        "--socket",
        str(socket),
    ]
    if owner:
        command.extend(["--attestation", str(owner)])
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "inference")]),
        "HF_HUB_OFFLINE": "1",
        "TIDE_INFERENCE_HOME": str(home),
        "HF_HOME": str(home / "hf"),
        "XDG_CACHE_HOME": str(home / "cache"),
        "TMPDIR": str(home / "tmp"),
        "TORCHINDUCTOR_CACHE_DIR": str(home / "inductor"),
        "TRITON_CACHE_DIR": str(home / "triton"),
    }
    env.setdefault("TORCHINDUCTOR_COMPILE_THREADS", "1")
    with subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL) as worker:
        try:
            deadline = time.monotonic() + 900
            while not socket.is_socket():
                if worker.poll() is not None:
                    raise RuntimeError(
                        f"{entry.model_id} failed to start. Check pinned local weights and worker stderr."
                    )
                if time.monotonic() > deadline:
                    raise TimeoutError("Worker startup timed out")
                time.sleep(0.1)
            health = request("health", {}, socket=str(socket))
            if (health["model"], health["revision"], health["device"]) != (
                entry.model_id,
                entry.revision,
                device,
            ):
                raise ValueError("Unexpected worker identity")
            yield str(socket), _positive(health["load_s"], "load_s")
        finally:
            worker.terminate()
            try:
                worker.wait(timeout=60)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait()
                raise
            finally:
                socket.unlink(missing_ok=True)


def _positive(value: Any, field: str) -> float:
    if not isinstance(value, (float, int)) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"Missing or invalid {field}")
    return float(value)


def _job(socket: str, params: Doc, *, cancel: bool = False) -> Doc:
    start = time.monotonic()
    job = request("submit", params, socket=socket)
    position = job["queue_position"]
    ref = {"job_id": job["job_id"]}
    running = None
    while job["state"] in ("queued", "running", "cancelling"):
        if time.monotonic() - start > 3600:
            raise TimeoutError("Generation timed out")
        if job["state"] == "running" and running is None:
            running = time.monotonic() - start
            if cancel:
                request("cancel", ref, socket=socket)
        if running is not None:
            time.sleep(0.05)
        else:
            time.sleep(0.005)
        job = request("status", ref, socket=socket)
    expected = "cancelled" if cancel else "succeeded"
    if job["state"] != expected or running is None:
        raise RuntimeError(
            f"Expected running then {expected}, got {job['state']} ({job.get('error', {}).get('code', '')})"
        )
    return {**job, "queue_position": position, "submit_to_running_observed_s": running}


def _measure(project: Path, take: Doc) -> None:
    source = take["source_id"]
    sidecar = record(project, source)
    rate, audio = read_native(project, source)
    for field in ("model", "revision", "prompt", "seed"):
        if sidecar["provenance"][field] != take[field]:
            raise ValueError(f"Incorrect {field} for {source}")
    if (
        audio.shape != (sidecar["frames"], 2)
        or rate != sidecar["sample_rate"]
        or rate != catalog()[take["model"]].sample_rate
        or not np.isfinite(audio).all()
    ):
        raise ValueError(f"Invalid native audio for {source}")
    rms = _positive(np.sqrt(np.mean(audio.astype(float) ** 2)).item(), "RMS")
    take.update(
        reopened_after_shutdown=True,
        peak=float(np.max(np.abs(audio))),
        rms_dbfs=20 * math.log10(rms),
        dc_offset=float(np.mean(audio)),
        silence_ratio=float(np.mean(np.max(np.abs(audio), axis=1) < 1e-3)),
        measured_duration_s=len(audio) / rate,
    )


def _pair(
    home: Path,
    project: Path,
    entry: ModelEntry,
    kind: str,
    evidence: Doc,
    owner: Path | None,
    cancel_duration_s: float | None = None,
) -> None:
    duration, prompt = CASES[kind]
    device = evidence["device"]
    pair: Doc = {}
    evidence["takes"][kind] = pair
    with _worker(home, entry, device, owner) as (socket, load):
        params = {
            "project": str(project),
            "kind": kind,
            "prompt": prompt,
            "duration_s": duration,
        }
        for seed, label in enumerate(("cold", "warm"), start=1):
            job = _job(socket, {**params, "seed": seed})
            if job["warm"] != (label == "warm"):
                raise ValueError(f"Unexpected worker warm state for {label}")
            metrics = {
                key: _positive(job[key], key)
                for key in (
                    "elapsed_s",
                    "inference_s",
                    "queue_position",
                    "submit_to_running_observed_s",
                )
            }
            peak = (
                _positive(job["peak_vram_mb"], "peak_vram_mb")
                if device == "cuda"
                else None
            )
            pair[label] = {
                **metrics,
                "model": entry.model_id,
                "revision": entry.revision,
                "prompt": prompt,
                "seed": seed,
                "duration_s": duration,
                "load_s": load,
                "peak_vram_mb": peak,
                "source_id": job["source_id"],
            }
        if cancel_duration_s is not None:
            sources = project / "sources"
            before = set(sources.iterdir())
            cancelled = _job(
                socket,
                {**params, "seed": 3, "duration_s": cancel_duration_s},
                cancel=True,
            )
            if cancelled.get("source_id") or before != set(sources.iterdir()):
                raise ValueError("Cancelled job promoted a source")
            evidence["cancel"] = {
                "state": "cancelled",
                "promoted": False,
                "kind": kind,
                "duration_s": cancel_duration_s,
            }
    for label in ("cold", "warm"):
        _measure(project, pair[label])
    pair["reopened_after_shutdown"] = True
    pair["peak_vram_mb"] = (
        max(pair[label]["peak_vram_mb"] for label in ("cold", "warm"))
        if device == "cuda"
        else None
    )


def run_real_acceptance(
    evidence_path: Path, *, allow_cpu: bool = False, owner: Path | None = None
) -> Doc:
    """Write portable measurements. Listening notes are reserved for independent review."""
    gpu = device_probe()
    opted = os.environ.get("TIDE_REAL_GPU") == "1"
    evidence: Doc = {
        "version": 1,
        "criterion": "AC3 real local generation",
        "status": "OPEN",
        "gpu": gpu,
        "opt_in": opted,
        "takes": {},
        "listening_notes": [],
        "rerun": "TIDE_REAL_GPU=1 inference/evaluate/real_acceptance.sh",
    }
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    if not allow_cpu and (not opted or not gpu["available"]):
        evidence["blocker"] = (
            gpu["reason"] if not gpu["available"] else "Set TIDE_REAL_GPU=1"
        )
    else:
        evidence["device"] = "cpu" if allow_cpu else "cuda"
        data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
        home = Path(
            os.environ.get("TIDE_INFERENCE_HOME", data / "tide/inference")
        ).resolve()
        project = evidence_path.resolve().parent / f"real-{uuid4().hex}"
        evidence["project"] = project.name
        try:
            evidence["rights_attestation"] = load_attestation(owner)
            plan = _models(home)
            evidence["missing_kinds"] = [kind for kind in CASES if kind not in plan]
            project.mkdir()
            cancel_kind = next(kind for kind in reversed(CASES) if kind in plan)
            for kind in CASES:
                if kind not in plan:
                    continue
                cancel_duration = (
                    {"ingredient": 12.0, "texture": 60.0, "music": 90.0}[kind]
                    if kind == cancel_kind
                    else None
                )
                _pair(home, project, plan[kind], kind, evidence, owner, cancel_duration)
            evidence["status"] = "OBSERVATION" if allow_cpu else "MEASURED"
            if (
                not allow_cpu
                and not evidence["missing_kinds"]
                and evidence["listening_notes"]
                and evidence["rights_attestation"]
            ):
                evidence["status"] = "VERIFIED"
        except (
            TideError,
            OSError,
            ValueError,
            RuntimeError,
            KeyError,
            TypeError,
            subprocess.TimeoutExpired,
        ) as exc:
            evidence["status"] = "FAILED"
            if isinstance(exc, TideError):
                evidence["error"] = f"{exc.code}: {exc.message}"
            elif isinstance(exc, subprocess.TimeoutExpired):
                evidence["error"] = "Worker failed to stop in time"
            else:
                evidence["error"] = (
                    exc.strerror
                    if isinstance(exc, OSError) and exc.strerror
                    else str(exc)
                )
    evidence_path.write_text(
        json.dumps(evidence, sort_keys=True, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="extend", nargs="+", choices=catalog())
    parser.add_argument(
        "--allow-cpu", action="store_true", help="Run CPU observations only"
    )
    parser.add_argument("--attestation", type=Path)
    args = parser.parse_args()
    if args.model:
        os.environ["TIDE_REAL_MODELS"] = ",".join(args.model)
    result = run_real_acceptance(
        ROOT / "build/sources/real_generation.json",
        allow_cpu=args.allow_cpu,
        owner=args.attestation,
    )
    print(json.dumps(result, sort_keys=True))
    return int(result["status"] in {"OPEN", "FAILED"})


if __name__ == "__main__":
    raise SystemExit(main())
