"""A deterministic in-process model double for server tests (never used outside tests)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

import numpy as np
from tide_inference.backend import Cancelled, GeneratedAudio, GenerationSpec


class FakeBackend:
    model_id = "fake-model"
    revision = "0" * 40
    device = "cpu"

    def __init__(self, step_s: float = 0.01, steps: int = 5) -> None:
        self.step_s, self.steps = step_s, steps
        self.loaded = False
        self.generations = 0
        self.gate = threading.Event()  # tests clear it to hold a job running
        self.gate.set()

    def load(self) -> float:
        self.loaded = True
        return 0.001

    def memory(self) -> dict[str, float | None]:
        return {"total_vram_mb": None, "free_vram_mb": None}

    def tool_versions(self) -> dict[str, str]:
        return {"fake": "1"}

    def generate(
        self,
        spec: GenerationSpec,
        progress: Callable[[float, str], None],
        cancelled: Callable[[], bool],
    ) -> GeneratedAudio:
        started = time.monotonic()
        for i in range(self.steps):
            while not self.gate.wait(0.01):
                if cancelled():
                    raise Cancelled()
            if cancelled():
                raise Cancelled()
            if spec.prompt == "boom":
                raise RuntimeError("synthetic model failure")
            time.sleep(self.step_s)
            progress((i + 1) / self.steps, f"step {i + 1}/{self.steps}")
        rate = 44100
        frames = int(rate * spec.duration_s)
        rng = np.random.default_rng(spec.seed)
        audio = (0.2 * rng.uniform(-1, 1, (frames, 2))).astype(np.float32)
        warm = self.generations > 0
        self.generations += 1
        return GeneratedAudio(
            rate=rate,
            audio=audio,
            inference_s=time.monotonic() - started,
            peak_vram_mb=None,
            warm=warm,
            settings={"steps": self.steps},
        )
