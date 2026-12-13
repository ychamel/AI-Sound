"""Ingest native audio into `<project>/sources/` as an immutable, hash-named master with a sidecar."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

Doc = dict[str, Any]


def ingest(project: Path, path: Path, metadata: Doc) -> Doc:
    """Copy `path` byte-for-byte to `sources/<sha256>.wav` and write the SourceRecord sidecar last. Return the record.

    Idempotent for identical bytes. A duplicate whose permissions conflict with the existing sidecar raises INVALID_INPUT
    naming the field and never changes the sidecar. Unresolvable `parents` raise MISSING_SOURCE.
    """
    raise NotImplementedError


def ingest_audio(project: Path, rate: int, audio: np.ndarray, metadata: Doc) -> Doc:
    """Write `(frames, channels)` float audio as a native 24-bit WAV at `rate`, then `ingest` it (used by the worker)."""
    raise NotImplementedError
