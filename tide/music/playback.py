"""Apply resolved decisions to rendered stems: level gating, section crossfades, positions."""

from __future__ import annotations

from typing import Any

import numpy as np

Doc = dict[str, Any]
Audio = np.ndarray


def state_at(music: Doc, initial: Doc, decisions: list[Doc], frame: int) -> Doc:
    """{section, level, score_frame} from applied decisions at a transport frame."""
    raise NotImplementedError


def music_layers(music: Doc, stems: dict[str, Audio], initial: Doc, decisions: list[Doc], frames: int) -> dict[str, Audio]:
    """Per-stem (frames, 2) float32 layers on the transport timeline; stem gain_db is not applied."""
    raise NotImplementedError
