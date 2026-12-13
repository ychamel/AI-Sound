"""Static facts about each supported model: repository, pinned revision, limits, kinds, defaults and licence text."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tide.common import TideError
from tide.worker.protocol import KINDS, MAX_SEED


@dataclass(frozen=True)
class ModelEntry:
    model_id: str  # e.g. "stable-audio-3-small-sfx"
    repo: str  # Hugging Face repo, e.g. "stabilityai/stable-audio-3-small-sfx"
    revision: str  # pinned 40-hex commit (docs/models.md)
    gated: bool
    post_trained: bool
    sample_rate: int  # native output rate
    max_duration_s: float
    kinds: tuple[str, ...]  # supported worker kinds
    default_steps: int
    default_cfg: float
    default_sampler: str
    device_note: str
    licenses: tuple[str, ...]


_REVISIONS = {
    "small-sfx": "05ca3857881c94a2b84026b1111c537d78f5f9f0",
    "small-music": "8bdfb53c6b0fbc62113cd571fd37373efe15fa14",
    "medium": "d4d3579395a8ac0df4ab13b5b1d7138ce7290f81",
    "small-sfx-base": "b332479a012f83c24c4381f331ce594284ec8a81",
    "small-music-base": "4249e9179cd64a03fc016919c88d0e6f2c5617f3",
    "medium-base": "c397d9a6912dc8b1f71a80e7b9673f4d307e7f8c",
}
_KINDS = {
    "small-sfx": ("ingredient", "texture"),
    "small-music": ("music", "texture"),
    "medium": KINDS,
}
_SETTINGS = {
    "steps",
    "cfg_scale",
    "sampler",
    "init_noise_level",
    "inpaint_start_s",
    "inpaint_end_s",
}
PRECISIONS = ("fp16", "fp32")


def catalog() -> dict[str, ModelEntry]:
    """Build the pinned catalog from the model cards in docs/models.md."""
    entries = {}
    for variant, revision in _REVISIONS.items():
        family = variant.removesuffix("-base")
        post = family == variant
        medium = family == "medium"
        model_id = f"stable-audio-3-{variant}"
        entries[model_id] = ModelEntry(
            model_id=model_id,
            repo=f"stabilityai/{model_id}",
            revision=revision,
            gated=post,
            post_trained=post,
            sample_rate=44100,
            max_duration_s=380 if medium else 120,
            kinds=_KINDS[family],
            default_steps=8 if post else 50,
            default_cfg=1.0 if post else 7.0,
            default_sampler="pingpong" if post else "euler",
            device_note="CUDA and FlashAttention 2 required"
            if medium
            else "CPU or CUDA",
            licenses=("Stability AI Community License", "Gemma Terms of Use"),
        )
    return entries


def _invalid(field: str, hint: str) -> TideError:
    return TideError("INVALID_INPUT", f"params.{field}", f"Invalid {field}.", hint)


def duration_range(entry: ModelEntry, kind: str) -> tuple[float, float]:
    """Return inclusive duration limits for a supported kind."""
    if kind not in KINDS:
        raise _invalid("kind", f"Choose one of {', '.join(KINDS)}.")
    if kind not in entry.kinds:
        alternative = next(m.model_id for m in catalog().values() if kind in m.kinds)
        raise TideError(
            "MODEL_UNAVAILABLE",
            "params.kind",
            f"{entry.model_id} cannot generate {kind}.",
            f"Start a worker with --model {alternative}.",
        )
    low, high = {
        "ingredient": (0.25, 12),
        "texture": (3, 60),
        "music": (5, entry.max_duration_s),
    }[kind]
    return low, min(high, entry.max_duration_s)


def _check_number(
    field: str, value: Any, low: float, high: float, *, integer: bool = False
) -> None:
    types = (int,) if integer else (int, float)
    if type(value) not in types or not low <= value <= high:
        label = "an integer" if integer else "a number"
        raise _invalid(field, f"Use {label} between {low} and {high}.")


def validate_request(entry: ModelEntry, params: dict) -> dict:
    """Check model limits and return settings with defaults applied."""
    limits = duration_range(entry, params.get("kind", ""))
    duration = params.get("duration_s")
    _check_number("duration_s", duration, *limits)
    _check_number("seed", params.get("seed"), 0, MAX_SEED, integer=True)
    supplied = params.get("settings", {})
    if not isinstance(supplied, dict) or supplied.keys() - _SETTINGS:
        raise _invalid("settings", f"Use only {', '.join(sorted(_SETTINGS))}.")
    settings = {
        "steps": entry.default_steps,
        "cfg_scale": entry.default_cfg,
        "sampler": entry.default_sampler,
        **supplied,
    }
    _check_number("settings.steps", settings["steps"], 1, 200, integer=True)
    _check_number("settings.cfg_scale", settings["cfg_scale"], 0, 20)
    if settings["sampler"] not in ("pingpong", "euler"):
        raise _invalid("settings.sampler", "Use pingpong or euler.")
    start, end = "inpaint_start_s", "inpaint_end_s"
    if settings.keys() & {"init_noise_level", start, end} and not params.get(
        "conditioning_id"
    ):
        raise _invalid(
            "conditioning_id", "Provide a conditioning source for audio editing."
        )
    if "init_noise_level" in settings:
        _check_number("settings.init_noise_level", settings["init_noise_level"], 0, 1)
    if start in settings or end in settings:
        for key in (start, end):
            _check_number(f"settings.{key}", settings.get(key), 0, params["duration_s"])
        if settings[start] >= settings[end]:
            raise _invalid(
                f"settings.{end}", "End the inpaint interval after its start."
            )
    return settings
