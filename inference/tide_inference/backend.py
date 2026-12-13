"""The seam between the job server and a model: a protocol plus plain data types (no torch)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np


class Cancelled(Exception):
    """Raised by a backend when `cancelled()` became true during generation."""


@dataclass(frozen=True)
class GenerationSpec:
    kind: str
    prompt: str
    seed: int
    duration_s: float
    settings: dict[str, Any]
    conditioning_rate: int | None = None
    conditioning_audio: np.ndarray | None = None  # (frames, channels) float


@dataclass
class GeneratedAudio:
    rate: int
    audio: np.ndarray  # (frames, 2) float
    inference_s: (
        float  # device-synchronised generation time, excludes queueing and load
    )
    peak_vram_mb: float | None  # None when not measurable (CPU or double)
    warm: bool  # False for the first generation after load
    settings: dict[str, Any] = field(
        default_factory=dict
    )  # fully resolved settings actually used


class Backend(Protocol):
    model_id: str
    revision: str
    device: str

    def load(self) -> float:
        """Load weights; return the measured load time in seconds."""

    def memory(self) -> dict[str, float | None]:
        """`{total_vram_mb, free_vram_mb}` with None when unknown."""

    def tool_versions(self) -> dict[str, str]: ...

    def generate(
        self,
        spec: GenerationSpec,
        progress: Callable[[float, str], None],
        cancelled: Callable[[], bool],
    ) -> GeneratedAudio: ...
