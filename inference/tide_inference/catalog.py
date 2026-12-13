"""Static facts about each supported model: repository, pinned revision, limits, kinds, defaults and licence text."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelEntry:
    model_id: str            # e.g. "stable-audio-3-small-sfx"
    repo: str                # Hugging Face repo, e.g. "stabilityai/stable-audio-3-small-sfx"
    revision: str            # pinned 40-hex commit (docs/models.md)
    gated: bool
    post_trained: bool
    sample_rate: int         # native output rate
    max_duration_s: float
    kinds: tuple[str, ...]   # supported worker kinds
    default_steps: int
    default_cfg: float
    default_sampler: str
    device_note: str
    licenses: tuple[str, ...]


def catalog() -> dict[str, ModelEntry]:
    """Every supported model, keyed by `model_id`, with the revisions listed in docs/models.md."""
    raise NotImplementedError


def duration_range(entry: ModelEntry, kind: str) -> tuple[float, float]:
    """Allowed `[min_s, max_s]` for a kind on this model (ingredient 0.25-12 s, texture 3-60 s, music 5 s up to the model maximum)."""
    raise NotImplementedError


def validate_request(entry: ModelEntry, params: dict) -> dict:
    """Server-side checks of kind, duration, seed and `settings` allow-list (`steps`, `cfg_scale`, `sampler`, `init_noise_level`,
    `inpaint_start_s`, `inpaint_end_s`) against the model. Returns resolved settings. Raises INVALID_INPUT or MODEL_UNAVAILABLE."""
    raise NotImplementedError
