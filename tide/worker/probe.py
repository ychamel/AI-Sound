"""Worker health with a bounded local device probe when the service is stopped."""

from __future__ import annotations

from typing import Any

Doc = dict[str, Any]


def device_probe(timeout_s: float = 10.0) -> Doc:
    """Query the GPU without touching the driver: bounded `nvidia-smi` plus `/proc/driver/nvidia/version`.

    Returns `{available: bool, reason: str|None, driver: str|None, kernel_module: str|None, nvml: str|None, gpu: str|None,
    total_vram_mb, free_vram_mb, next_action: str|None}` with null for unknown values. A driver/library mismatch is reported
    with both versions. Never raises for a missing or failing tool.
    """
    raise NotImplementedError


def probe(timeout_s: float = 10.0) -> Doc:
    """worker.v1 health result `{available, reason, device, total_vram_mb, free_vram_mb, model, revision, warm, queue_depth}`.

    Asks the running service first. If no service answers, returns `available: false`, reason naming the stopped service and
    the device probe outcome, plus additive `service: "stopped"`, `gpu: <device_probe>` and `next_action`. Never raises.
    """
    raise NotImplementedError
