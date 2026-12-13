"""Pack clearance of review renders: may a rendered WAV derived from a bank be redistributed?

Review renders (cue/family/scene WAVs, A/B mixes) mix several assets. They are
distributable as standalone audio only when every contributing asset is allowed for
the `pack` use (ARC-010). Pure functions over parsed bank and trace documents.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

Doc = dict[str, Any]


@dataclass(frozen=True)
class Clearance:
    """Outcome for one render target."""

    target: str
    cleared: bool
    asset_ids: tuple[str, ...]  # every contributing asset, sorted
    reasons: tuple[str, ...]    # Reason.text() of each blocking asset, prefixed by its asset id


def contributing_assets(bank: Doc, traces: dict[str, Doc], target: str) -> tuple[str, ...]:
    """Asset ids a render of `target` is built from (sorted).

    target is `cue:<id>` (the cue asset), `event:<id>` (all take, start and release cue
    assets), `score:<id>` (all stems plus assets of transition stinger events) or
    `scene:<id>` (every asset in the trace plays, every stem of its music score and the
    assets of its stinger events). Raises TideError BAD_REFERENCE for an unknown target id
    and INVALID_INPUT for a malformed target.
    """
    raise NotImplementedError


def pack_clearance(bank: Doc, traces: dict[str, Doc], target: str) -> Clearance:
    """Clearance of a render of `target` for redistribution as a standalone pack file.

    cleared is True only if closure.decide_assets(bank, "pack") allows every contributing
    asset. Game-only, unknown, missing-evidence and derived-from-excluded assets block it.
    """
    raise NotImplementedError
