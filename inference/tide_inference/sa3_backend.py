"""Real Stable Audio 3 backend over the `stable_audio_3` package. torch and the model package import lazily inside methods."""

from __future__ import annotations

from tide_inference.backend import GeneratedAudio, GenerationSpec


class StableAudio3Backend:
    def __init__(self, model_id: str, revision: str, device: str, models_dir: str) -> None:
        raise NotImplementedError
