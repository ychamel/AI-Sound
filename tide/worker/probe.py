"""Worker health with a bounded local NVIDIA device probe when the service is stopped."""

from __future__ import annotations

import csv
import math
import re
import subprocess
from pathlib import Path
from typing import Any

from tide.worker.client import request

Doc = dict[str, Any]
_KERNEL_VERSION_FILE = Path("/proc/driver/nvidia/version")
_NVML_VERSION = re.compile(r"NVML library version:\s*([^\s]+)", re.IGNORECASE)
_KERNEL_VERSION = re.compile(r"Kernel Module\b.*?\b(\d+(?:\.\d+)+)\b", re.IGNORECASE)
_NVIDIA_SMI_ARGS = (
    "nvidia-smi",
    "--query-gpu=name,memory.total,memory.free,driver_version",
    "--format=csv,noheader,nounits",
)
_MISMATCH_ACTION = "Reload the matching kernel module or restart the host; this requires an owner action."


def _kernel_module_version() -> str | None:
    try:
        contents = _KERNEL_VERSION_FILE.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = _KERNEL_VERSION.search(contents)
    return match.group(1) if match else None


def _first_line(*outputs: str) -> str:
    for output in outputs:
        for line in output.splitlines():
            if line.strip():
                return line.strip()
    return ""


def _unavailable(
    reason: str,
    *,
    kernel_module: str | None,
    nvml: str | None = None,
    driver: str | None = None,
    gpu: str | None = None,
    next_action: str | None = None,
) -> Doc:
    return {
        "available": False,
        "reason": reason,
        "driver": driver,
        "kernel_module": kernel_module,
        "nvml": nvml,
        "gpu": gpu,
        "total_vram_mb": None,
        "free_vram_mb": None,
        "next_action": next_action,
    }


def _memory_mb(value: str) -> int | None:
    value = value.strip()
    return int(value) if value.isdecimal() else None


def device_probe(timeout_s: float = 10.0) -> Doc:
    """Query the first NVIDIA GPU with a timeout, reporting driver mismatch details."""
    kernel_module = _kernel_module_version()
    try:
        if (
            isinstance(timeout_s, bool)
            or not isinstance(timeout_s, (int, float))
            or not math.isfinite(timeout_s)
            or timeout_s <= 0
        ):
            return _unavailable(
                "nvidia-smi probe timed out setting is invalid",
                kernel_module=kernel_module,
            )
        completed = subprocess.run(
            _NVIDIA_SMI_ARGS,
            capture_output=True,
            text=True,
            timeout=float(timeout_s),
            check=False,
        )
    except FileNotFoundError:
        return _unavailable(
            "nvidia-smi not found; no NVIDIA driver tooling on PATH",
            kernel_module=kernel_module,
        )
    except subprocess.TimeoutExpired:
        return _unavailable("nvidia-smi timed out", kernel_module=kernel_module)
    except OSError as exc:
        return _unavailable(
            f"Could not run nvidia-smi: {exc}", kernel_module=kernel_module
        )
    except (OverflowError, TypeError, ValueError) as exc:
        return _unavailable(
            f"Could not run nvidia-smi: {exc}", kernel_module=kernel_module
        )

    stdout = completed.stdout or ""
    stderr = completed.stderr or ""
    output = f"{stdout}\n{stderr}"
    nvml_match = _NVML_VERSION.search(output)
    nvml = nvml_match.group(1) if nvml_match else None

    if completed.returncode != 0:
        lowered = output.lower()
        if "driver/library version mismatch" in lowered or (
            "nvml" in lowered and "mismatch" in lowered
        ):
            module_label = kernel_module or "unknown"
            nvml_label = nvml or "unknown"
            return _unavailable(
                f"NVIDIA driver/library version mismatch: kernel module {module_label}, NVML {nvml_label}",
                kernel_module=kernel_module,
                nvml=nvml,
                next_action=_MISMATCH_ACTION,
            )
        detail = _first_line(stdout, stderr)
        reason = f"nvidia-smi exited with status {completed.returncode}"
        if detail:
            reason = f"{reason}: {detail}"
        return _unavailable(reason, kernel_module=kernel_module, nvml=nvml)

    first_record = _first_line(stdout)
    if not first_record:
        return _unavailable(
            "nvidia-smi returned no GPU records", kernel_module=kernel_module
        )
    try:
        fields = next(csv.reader([first_record], skipinitialspace=True))
    except (csv.Error, StopIteration):
        fields = []
    if len(fields) != 4:
        return _unavailable(
            f"nvidia-smi returned an invalid GPU record: {first_record}",
            kernel_module=kernel_module,
        )

    gpu, total_text, free_text, driver_text = (field.strip() for field in fields)
    if not gpu:
        return _unavailable(
            f"nvidia-smi returned an invalid GPU record: {first_record}",
            kernel_module=kernel_module,
        )
    return {
        "available": True,
        "reason": None,
        "driver": driver_text if driver_text and driver_text.upper() != "N/A" else None,
        "kernel_module": kernel_module,
        "nvml": nvml,
        "gpu": gpu,
        "total_vram_mb": _memory_mb(total_text),
        "free_vram_mb": _memory_mb(free_text),
        "next_action": None,
    }


def _empty_health(
    reason: str, *, service: str, next_action: str | None = None, gpu: Doc | None = None
) -> Doc:
    return {
        "available": False,
        "reason": reason,
        "device": None,
        "total_vram_mb": gpu.get("total_vram_mb") if gpu else None,
        "free_vram_mb": gpu.get("free_vram_mb") if gpu else None,
        "model": None,
        "revision": None,
        "warm": None,
        "queue_depth": None,
        "service": service,
        "gpu": gpu,
        "next_action": next_action,
    }


def probe(timeout_s: float = 10.0) -> Doc:
    """Ask the worker first, then return bounded local diagnostics if it is unavailable."""
    try:
        health = request("health", {}, timeout_s=min(float(timeout_s), 2.0))
        result = dict(health)
        result["service"] = "running"
        return result
    except Exception as exc:  # noqa: BLE001 - any failure must become a health report
        code = getattr(exc, "code", None)
        if code != "WORKER_UNAVAILABLE":
            message = getattr(exc, "message", str(exc))
            hint = getattr(exc, "hint", None)
            return _empty_health(
                f"Worker health request failed: {message}",
                service="error",
                next_action=hint or None,
            )

    try:
        gpu = device_probe(timeout_s=timeout_s)
    except Exception as exc:  # noqa: BLE001 - health probing must never raise
        gpu = _unavailable(f"GPU probe failed: {exc}", kernel_module=None)

    device_reason = gpu.get("reason")
    if not device_reason:
        device_reason = f"{gpu.get('gpu') or 'GPU'} detected"
    reason = f"worker not running; device: {device_reason}"
    next_action = (
        gpu.get("next_action")
        or "Start the worker with inference/serve.sh --model <id>."
    )
    return _empty_health(reason, service="stopped", next_action=next_action, gpu=gpu)
