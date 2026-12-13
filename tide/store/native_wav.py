"""Native WAV facts and writing: header inspection and PCM24 archival writer."""

from __future__ import annotations

from pathlib import Path

import numpy as np


def wav_format(path: Path) -> dict[str, int | str]:
    """Header facts `{rate, channels, bit_depth, format("pcm"|"float"), frames}`; raises INVALID_INPUT."""
    raise NotImplementedError


def write_native(path: Path, rate: int, audio: np.ndarray) -> None:
    """Write `(frames, channels)` float audio as 24-bit PCM WAV at `rate` (no resample, no normalization, no clipping: raise INVALID_INPUT beyond [-1, 1])."""
    raise NotImplementedError
