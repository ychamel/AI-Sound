"""Rights closure: decide per asset whether it may ship for one intended use.

Pure functions over a bank document (see design/interfaces/rights.v1.md). No file I/O.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

Doc = dict[str, Any]
USES = ("game", "pack")

# Stable reason codes carried into rights.json `excluded[].reason`.
RIGHTS_DENY = "RIGHTS_DENY"
RIGHTS_UNKNOWN = "RIGHTS_UNKNOWN"
EVIDENCE_MISSING = "EVIDENCE_MISSING"
LINEAGE_MISSING = "LINEAGE_MISSING"
LINEAGE_UNRESOLVED = "LINEAGE_UNRESOLVED"
MODEL_UNVERIFIED = "MODEL_UNVERIFIED"
INPUT_EXCLUDED = "INPUT_EXCLUDED"


@dataclass(frozen=True)
class Reason:
    """One cause for excluding an asset."""

    code: str
    message: str
    source_ids: tuple[str, ...] = ()

    def text(self) -> str:
        return f"{self.code}: {self.message}"


@dataclass(frozen=True)
class AssetDecision:
    """Release decision for one asset and one use."""

    asset_id: str
    allowed: bool
    reasons: tuple[Reason, ...]
    source_ids: tuple[str, ...]  # every native source reached transitively, sorted


def decide_assets(bank: Doc, use: str) -> dict[str, AssetDecision]:
    """Decide every asset in `bank["assets"]` for `use` ("game" or "pack").

    An asset is allowed only when all of these hold (rights.v1.md "Release decision"):
    - its `lineage` is nonempty and every Contribution has rights[use] == "allow" with
      nonempty holder, license and evidence (never inferred from the other use);
    - a `model` Contribution also names model, revision, prompt and seed;
    - each of `source_ids` and each `input_hashes` entry that is a key of bank["sources"]
      resolves, and that SourceRecord and all its `parents` ancestors pass the same
      Contribution test for `use`;
    - each `input_hashes` entry that is a key of bank["assets"] is itself allowed
      (derived/mixed assets inherit exclusion). Other hashes are document evidence only.
    Returns one decision per asset, keyed by asset id. All reasons are collected.

    Raises TideError BAD_REFERENCE (path "bank.json#/sources/<id>/parents/<i>") for a
    dangling parent, INVALID_DOCUMENT for a parent cycle or a derivation cycle between
    assets, INVALID_INPUT for an unknown `use`. An asset naming a missing source is
    excluded (LINEAGE_UNRESOLVED), not an error.
    """
    raise NotImplementedError
