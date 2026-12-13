"""Offline Stable Audio 3 adapter for one resident model and serial generation."""

import json
import os
from collections.abc import Callable
from functools import partial
from importlib import import_module
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from typing import Any

import numpy as np

from tide.common import TideError
from tide.worker.probe import device_probe
from tide_inference.backend import Cancelled, GeneratedAudio, GenerationSpec
from tide_inference.catalog import PRECISIONS, catalog

_MIB = 1024**2


def _local_model(directory: Path, device: str, *, half: bool) -> Any:
    """Mirror upstream from_pretrained without its unpinned Hub resolution."""
    library = import_module("stable_audio_3")
    loading = import_module("stable_audio_3.loading_utils")
    config = json.loads((directory / "model_config.json").read_text(encoding="utf-8"))
    for conditioner in config["model"]["conditioning"]["configs"]:
        if conditioner["type"] == "t5gemma":
            # Base configs also reference the gated post-trained repo by default.
            conditioner["config"]["model_path"] = str(directory.resolve())
    model = loading.load_diffusion_cond(
        config, str(directory / "model.safetensors"), device=device, model_half=half
    )
    model.use_lora = False
    model.lora_names = []
    return library.StableAudioModel(model, config, device, half)


def _arguments(spec: GenerationSpec, settings: dict[str, Any]) -> dict[str, Any]:
    """Map the worker's resolved settings to the pinned generate API."""
    args = {
        "prompt": spec.prompt,
        "seed": spec.seed,
        "duration": spec.duration_s,
        "steps": settings["steps"],
        "cfg_scale": settings["cfg_scale"],
        "sampler_type": settings["sampler"],
        "disable_tqdm": True,
    }
    if spec.conditioning_audio is not None:
        source = (
            spec.conditioning_rate,
            np.asarray(spec.conditioning_audio, dtype=np.float32),
        )
        if "inpaint_start_s" in settings:
            args.update(
                inpaint_audio=source,
                inpaint_mask_start_seconds=settings["inpaint_start_s"],
                inpaint_mask_end_seconds=settings["inpaint_end_s"],
            )
        if "inpaint_start_s" not in settings or "init_noise_level" in settings:
            args.update(
                init_audio=source,
                init_noise_level=settings.setdefault("init_noise_level", 1.0),
            )
    return args


class StableAudio3Backend:
    """Pass a custom loader(directory, device) to exercise CPU behavior without torch."""

    def __init__(
        self,
        model_id: str,
        revision: str,
        device: str,
        models_dir: str,
        *,
        precision: str | None = None,
        loader: Callable[[Path, str], Any] | None = None,
    ) -> None:
        self.model_id = model_id
        self.revision = revision
        self.device = device
        self.precision = (
            ("fp16" if device == "cuda" else "fp32") if precision is None else precision
        )
        if self.precision not in PRECISIONS or (
            device == "cpu" and self.precision == "fp16"
        ):
            raise TideError(
                "INVALID_INPUT",
                "precision",
                f"Unsupported precision {self.precision} for {device}.",
                "Use fp32 on CPU or choose fp16 or fp32 on CUDA.",
            )
        self._entry = catalog()[model_id]
        self._directory = Path(models_dir) / model_id
        self._loader = (
            partial(_local_model, half=self.precision == "fp16")
            if loader is None
            else loader
        )
        self._cuda: Any = None
        self._model: Any = None
        self._warm = False

    def _validate_snapshot(self) -> None:
        marker = self._directory / "revision.json"
        try:
            data = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if not (
            isinstance(data, dict)
            and data.get("revision") == self.revision == self._entry.revision
            and data.get("repo", self._entry.repo) == self._entry.repo
        ):
            raise TideError(
                "MODEL_UNAVAILABLE",
                str(marker),
                f"Missing or mismatched revision. Expected {self._entry.revision}.",
                f"Run python -m tide_inference.fetch --model {self.model_id} and use the pinned revision.",
            )

    def load(self) -> float:
        """Validate local provenance before initializing the model or device."""
        start = perf_counter()
        self._validate_snapshot()
        os.environ["HF_HUB_OFFLINE"] = "1"
        if self.device == "cuda":
            self._cuda = import_module("torch").cuda
            if not self._cuda.is_available():
                probe = device_probe()
                raise TideError(
                    "MODEL_UNAVAILABLE",
                    "device",
                    f"CUDA unavailable. {probe['reason']}",
                    probe["next_action"] or "Check the CUDA installation.",
                )
        elif self.device != "cpu" or "medium" in self.model_id:
            raise TideError(
                "MODEL_UNAVAILABLE",
                "device",
                f"Unsupported device {self.device} for {self.model_id}.",
                "Use CUDA or select a small model for CPU.",
            )
        try:
            self._model = self._loader(self._directory, self.device)
            if self._cuda is not None:
                self._cuda.synchronize()
        except (ImportError, OSError, ValueError, KeyError, RuntimeError) as exc:
            raise TideError(
                "MODEL_UNAVAILABLE",
                self.model_id,
                f"Offline load failed. {exc}",
                "Check the inference installation and fetch the complete pinned snapshot.",
            ) from exc
        self._warm = False
        return perf_counter() - start

    def memory(self) -> dict[str, float | None]:
        """Report current CUDA memory when measured."""
        if self._cuda is None:
            return {"total_vram_mb": None, "free_vram_mb": None}
        free, total = self._cuda.mem_get_info()
        return {"total_vram_mb": total / _MIB, "free_vram_mb": free / _MIB}

    def tool_versions(self) -> dict[str, str]:
        return {
            name: version(name)
            for name in (
                "torch",
                "torchaudio",
                "stable-audio-3",
                "transformers",
                "numpy",
            )
        }

    def generate(
        self,
        spec: GenerationSpec,
        progress: Callable[[float, str], None],
        cancelled: Callable[[], bool],
    ) -> GeneratedAudio:
        """Generate one native stereo take, polling cancellation at sampler steps."""
        if self._model is None:
            raise TideError(
                "MODEL_UNAVAILABLE",
                self.model_id,
                "Model is not loaded.",
                "Load the model first.",
            )
        settings = {
            "steps": self._entry.default_steps,
            "cfg_scale": self._entry.default_cfg,
            "sampler": self._entry.default_sampler,
            **spec.settings,
        }

        def stage(fraction: float, label: str) -> None:
            progress(fraction, label)
            if cancelled():
                raise Cancelled()

        def step(info: dict[str, Any]) -> None:
            done = info["i"] + 1
            stage(0.05 + 0.85 * done / settings["steps"], "sample")
            if done == settings["steps"]:
                stage(0.92, "decode")

        stage(0.02, "encode prompt")
        if self._cuda is not None:
            self._cuda.reset_peak_memory_stats()
        start = perf_counter()
        args = _arguments(spec, settings)
        result = self._model.generate(
            callback=step, sample_size=self._model.model_config["sample_size"], **args
        )
        stage(0.95, "transfer")
        audio = np.ascontiguousarray(result[0].cpu().numpy().T, dtype=np.float32)
        peak = None
        if self._cuda is not None:
            self._cuda.synchronize()
            peak = self._cuda.max_memory_allocated() / _MIB
            settings["peak_vram_reserved_mb"] = self._cuda.max_memory_reserved() / _MIB
        elapsed = perf_counter() - start
        if audio.ndim != 2 or audio.shape[1] != 2:
            raise TideError(
                "CHECK_FAILED",
                "audio",
                "Expected stereo output.",
                "Check the model configuration.",
            )
        warm, self._warm = self._warm, True
        settings["precision"] = self.precision
        return GeneratedAudio(
            self._entry.sample_rate, audio, elapsed, peak, warm, settings
        )
