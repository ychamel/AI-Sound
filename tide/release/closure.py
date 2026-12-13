"""Rights closure: decide per asset whether it may ship for one intended use.

Pure functions over a bank document (see design/interfaces/rights.v1.md). No file I/O.
"""

from __future__ import annotations

from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from typing import Any

from tide.common import TideError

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
    if use not in USES:
        raise TideError(
            "INVALID_INPUT",
            "bank.json#/use",
            f"Unknown use {use!r}",
            "Choose game or pack.",
        )

    sources = bank["sources"]
    ancestors = _source_closures(sources)
    source_reasons = {
        sid: _check_contribution(record.get("provenance") or {}, use, (sid,))
        for sid, record in sources.items()
    }

    assets = bank["assets"]
    hashes = {
        aid: {
            h
            for part in asset.get("lineage") or []
            for h in part.get("input_hashes", [])
        }
        for aid, asset in assets.items()
    }
    inputs = {aid: sorted(values & assets.keys()) for aid, values in hashes.items()}
    decisions: dict[str, AssetDecision] = {}
    for aid in _dependency_order(inputs, "assets"):
        asset = assets[aid]
        reasons: list[Reason] = []
        lineage = asset.get("lineage") or []
        if not lineage:
            reasons.append(Reason(LINEAGE_MISSING, "Asset has no contributions"))
        for part in lineage:
            reasons.extend(_check_contribution(part, use))

        native = set(asset.get("source_ids", [])) | (hashes[aid] & sources.keys())
        reached: set[str] = set()
        for sid in sorted(native):
            if sid in ancestors:
                reached.update(ancestors[sid])
            else:
                reasons.append(
                    Reason(LINEAGE_UNRESOLVED, f"Missing source {sid}", (sid,))
                )
        for sid in sorted(reached):
            reasons.extend(source_reasons[sid])

        for dependency in inputs[aid]:
            decision = decisions[dependency]
            reached.update(decision.source_ids)
            if not decision.allowed:
                causes = {
                    sid for reason in decision.reasons for sid in reason.source_ids
                }
                reasons.append(
                    Reason(
                        INPUT_EXCLUDED,
                        f"Excluded input asset {dependency}",
                        tuple(sorted(causes)),
                    )
                )

        decisions[aid] = AssetDecision(
            aid, not reasons, tuple(dict.fromkeys(reasons)), tuple(sorted(reached))
        )
    return decisions


def _dependency_order(graph: dict[str, list[str]], section: str) -> list[str]:
    try:
        return list(TopologicalSorter(graph).static_order())
    except CycleError as error:
        cycle = error.args[1]
        raise TideError(
            "INVALID_DOCUMENT",
            f"bank.json#/{section}/{cycle[0]}",
            f"Dependency cycle involving {cycle[0]}",
            "Remove the circular reference.",
        ) from error


def _source_closures(sources: Doc) -> dict[str, set[str]]:
    parents = {sid: record.get("parents", []) for sid, record in sources.items()}
    for sid, dependencies in parents.items():
        for index, parent in enumerate(dependencies):
            if parent not in sources:
                raise TideError(
                    "BAD_REFERENCE",
                    f"bank.json#/sources/{sid}/parents/{index}",
                    f"Missing parent source {parent}",
                    "Include the parent record or correct the source ID.",
                )

    closures: dict[str, set[str]] = {}
    for sid in _dependency_order(parents, "sources"):
        closures[sid] = {sid}
        for parent in parents[sid]:
            closures[sid].update(closures[parent])
    return closures


def _nonempty(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _check_contribution(
    part: Doc, use: str, source_ids: tuple[str, ...] = ()
) -> list[Reason]:
    rights = part.get("rights") or {}
    reasons = []
    permission = rights.get(use)
    if permission == "deny":
        reasons.append(Reason(RIGHTS_DENY, f"{use} use denied", source_ids))
    elif permission != "allow":
        reasons.append(
            Reason(RIGHTS_UNKNOWN, f"No explicit {use} permission", source_ids)
        )

    evidence = rights.get("evidence")
    if not (
        _nonempty(rights.get("holder"))
        and _nonempty(rights.get("license"))
        and isinstance(evidence, list)
        and evidence
        and all(map(_nonempty, evidence))
    ):
        reasons.append(
            Reason(
                EVIDENCE_MISSING, "Incomplete holder, license or evidence", source_ids
            )
        )

    if part.get("kind") == "model" and not (
        all(_nonempty(part.get(key)) for key in ("model", "revision", "prompt"))
        and type(part.get("seed")) is int
    ):
        reasons.append(
            Reason(
                MODEL_UNVERIFIED,
                "Incomplete model, revision, prompt or integer seed",
                source_ids,
            )
        )
    return reasons
