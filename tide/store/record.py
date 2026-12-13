"""SourceRecord construction and validation (pure; no file writes)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

Doc = dict[str, Any]


def validate_metadata(metadata: Doc) -> Doc:
    """Normalise ingest metadata `{tags, pitch_hz, provenance, parents}`; raise INVALID_INPUT with the JSON pointer of the first fault.

    Requires provenance per rights.v1 (kind, origin, input_hashes, settings, tools, rights). A `model` contribution also requires
    prompt, seed, model and revision. Rights `holder`, `license`, `evidence` must be nonempty when game or pack is `allow`.
    """
    raise NotImplementedError


def build_record(source_id: str, native: Doc, metadata: Doc) -> Doc:
    """SourceRecord from measurements (`wav_format` result) and normalised metadata; adds `bit_depth` (additive)."""
    raise NotImplementedError


def validate_record(record: Doc, *, path: str) -> None:
    """Raise INVALID_DOCUMENT or UNSUPPORTED_VERSION for a malformed sidecar."""
    raise NotImplementedError


def rights_conflict(existing: Doc, incoming: Doc) -> str | None:
    """JSON pointer of the first differing permission field (`game`, `pack`, `holder`, `license`) or None."""
    raise NotImplementedError
