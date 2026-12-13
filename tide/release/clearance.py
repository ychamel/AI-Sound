"""Pack clearance of review renders: may a rendered WAV derived from a bank be redistributed?

Review renders (cue/family/scene WAVs, A/B mixes) mix several assets. They are
distributable as standalone audio only when every contributing asset is allowed for
the `pack` use (ARC-010). Pure functions over parsed bank and trace documents.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tide.common import TideError
from tide.release.closure import decide_assets

Doc = dict[str, Any]


@dataclass(frozen=True)
class Clearance:
    """Outcome for one render target."""

    target: str
    cleared: bool
    asset_ids: tuple[str, ...]  # every contributing asset, sorted
    reasons: tuple[
        str, ...
    ]  # Reason.text() of each blocking asset, prefixed by its asset id


def contributing_assets(
    bank: Doc, traces: dict[str, Doc], target: str
) -> tuple[str, ...]:
    """Asset ids a render of `target` is built from (sorted).

    target is `cue:<id>` (the cue asset), `event:<id>` (all take, start and release cue
    assets), `score:<id>` (all stems plus assets of transition stinger events) or
    `scene:<id>` (every asset in the trace plays, every stem of its music score and the
    assets of its stinger events). Raises TideError BAD_REFERENCE for an unknown target id
    and INVALID_INPUT for a malformed target.
    """
    if not isinstance(target, str):
        raise TideError(
            "INVALID_INPUT",
            "target",
            "Render target must be a string",
            "Use cue:<id>, event:<id>, score:<id> or scene:<id>.",
        )

    kind, separator, object_id = target.partition(":")
    if not separator or not kind or not object_id or ":" in object_id:
        raise TideError(
            "INVALID_INPUT",
            "target",
            f"Malformed render target {target!r}",
            "Use cue:<id>, event:<id>, score:<id> or scene:<id>.",
        )

    if kind not in {"cue", "event", "score", "scene"}:
        raise TideError(
            "INVALID_INPUT",
            "target",
            f"Unknown render target kind {kind!r}",
            "Use cue, event, score or scene.",
        )

    assets: set[str] = set()

    def referenced_asset(asset_id: Any) -> str:
        if not isinstance(asset_id, str) or asset_id not in bank.get("assets", {}):
            raise TideError(
                "BAD_REFERENCE",
                "target",
                f"Unknown asset {asset_id!r}",
                "Repair the bank reference before rendering.",
            )
        return asset_id

    def cue_asset(cue_id: Any) -> str:
        cue = bank.get("cues", {}).get(cue_id) if isinstance(cue_id, str) else None
        if cue is None:
            raise TideError(
                "BAD_REFERENCE",
                "target",
                f"Unknown cue {cue_id!r}",
                "Repair the bank reference before rendering.",
            )
        return referenced_asset(cue.get("asset_id"))

    def event_assets(event_id: Any, auxiliary_only: bool = False) -> set[str]:
        event = (
            bank.get("events", {}).get(event_id) if isinstance(event_id, str) else None
        )
        if event is None:
            raise TideError(
                "BAD_REFERENCE",
                "target",
                f"Unknown event {event_id!r}",
                "Repair the bank reference before rendering.",
            )
        cue_ids = (
            []
            if auxiliary_only
            else [take.get("cue_id") for take in event.get("takes", [])]
        )
        cue_ids.extend(
            event.get(key)
            for key in ("start_cue_id", "release_cue_id")
            if event.get(key)
        )
        return {cue_asset(cue_id) for cue_id in cue_ids}

    def score_assets(score_id: Any) -> set[str]:
        score = (
            bank.get("scores", {}).get(score_id) if isinstance(score_id, str) else None
        )
        if score is None:
            raise TideError(
                "BAD_REFERENCE",
                "target",
                f"Unknown score {score_id!r}",
                "Repair the bank reference before rendering.",
            )
        score_asset_ids = {
            referenced_asset(stem.get("asset_id"))
            for stem in score.get("stems", {}).values()
        }
        for transition in score.get("transitions", []):
            stinger_event_id = transition.get("stinger_event_id")
            if stinger_event_id:
                score_asset_ids.update(event_assets(stinger_event_id))
        return score_asset_ids

    if kind == "cue":
        cue = bank.get("cues", {}).get(object_id)
        if cue is None:
            raise TideError(
                "BAD_REFERENCE",
                "target",
                f"Unknown cue {object_id!r}",
                "Use a cue id present in the bank.",
            )
        assets.add(referenced_asset(cue.get("asset_id")))
    elif kind == "event":
        assets.update(event_assets(object_id))
    elif kind == "score":
        assets.update(score_assets(object_id))
    else:
        scene = bank.get("scenes", {}).get(object_id)
        if scene is None:
            raise TideError(
                "BAD_REFERENCE",
                "target",
                f"Unknown scene {object_id!r}",
                "Use a scene id present in the bank.",
            )
        trace = traces.get(object_id)
        if trace is None:
            raise TideError(
                "BAD_REFERENCE",
                "target",
                f"No trace supplied for scene {object_id!r}",
                "Load the scene trace before checking clearance.",
            )

        for play in trace.get("plays", []):
            if "asset_id" in play and play["asset_id"] is not None:
                assets.add(referenced_asset(play["asset_id"]))
            # The mixer also renders the event's start and release cues around the take.
            if play.get("event_id"):
                assets.update(event_assets(play["event_id"], auxiliary_only=True))

        score_ids = {
            music.get("score_id")
            for music in (trace.get("music"), scene.get("music"))
            if isinstance(music, dict) and music.get("score_id")
        }
        for score_id in score_ids:
            assets.update(score_assets(score_id))

        for decision in trace.get("decisions", []):
            stinger_event_id = decision.get("stinger_event_id")
            if stinger_event_id:
                assets.update(event_assets(stinger_event_id))

    return tuple(sorted(assets))


def pack_clearance(bank: Doc, traces: dict[str, Doc], target: str) -> Clearance:
    """Clearance of a render of `target` for redistribution as a standalone pack file.

    cleared is True only if closure.decide_assets(bank, "pack") allows every contributing
    asset. Game-only, unknown, missing-evidence and derived-from-excluded assets block it.
    """
    asset_ids = contributing_assets(bank, traces, target)
    decisions = decide_assets(bank, "pack")
    reasons = tuple(
        sorted(
            f"{asset_id}: {reason.text()}"
            for asset_id in asset_ids
            for reason in decisions[asset_id].reasons
        )
    )
    return Clearance(target, not reasons, asset_ids, reasons)
