"""Provenance for a generated take, including the owner attestation that may grant release rights."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tide_inference.backend import GenerationSpec

Doc = dict[str, Any]


def load_attestation(path: Path | None) -> Doc | None:
    """Read `{holder, game, pack, evidence[]}` supplied by the owner; raise INVALID_INPUT if malformed. None when not given."""
    raise NotImplementedError


def model_contribution(entry: "object", spec: GenerationSpec, resolved: Doc, tools: dict[str, str],
                       input_hashes: list[str], attestation: Doc | None) -> Doc:
    """A `model` Contribution (rights.v1). Without an attestation `game` and `pack` are `unknown`. Attribution always carries
    "Powered by Stability AI" and the licence names; evidence cites the pinned model revision and licence files."""
    raise NotImplementedError
