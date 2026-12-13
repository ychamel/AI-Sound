"""Build deterministic asset and source provenance from a projected bank."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

Doc = dict[str, Any]


def build_provenance(bank: Doc) -> Doc:
    """Describe asset roots and retained source records in a projected bank."""
    cues_by_asset: dict[str, set[str]] = {
        asset_id: set() for asset_id in bank["assets"]
    }
    for cue_id, cue in bank["cues"].items():
        asset_id = cue.get("asset_id")
        if asset_id in cues_by_asset:
            cues_by_asset[asset_id].add(cue_id)

    events_by_asset: dict[str, set[str]] = {
        asset_id: set() for asset_id in bank["assets"]
    }
    for event_id, event in bank["events"].items():
        cue_ids = {take.get("cue_id") for take in event.get("takes", [])}
        cue_ids.update(
            event[field]
            for field in ("start_cue_id", "release_cue_id")
            if field in event
        )
        for cue_id in cue_ids:
            cue = bank["cues"].get(cue_id)
            if cue and cue.get("asset_id") in events_by_asset:
                events_by_asset[cue["asset_id"]].add(event_id)

    scores_by_asset: dict[str, set[str]] = {
        asset_id: set() for asset_id in bank["assets"]
    }
    for score_id, score in bank["scores"].items():
        for stem in score.get("stems", {}).values():
            asset_id = stem.get("asset_id")
            if asset_id in scores_by_asset:
                scores_by_asset[asset_id].add(score_id)

    assets: Doc = {}
    for asset_id in sorted(bank["assets"]):
        asset = bank["assets"][asset_id]
        lineage = asset.get("lineage", [])
        first_rights = (lineage[0].get("rights") or {}) if lineage else {}
        assets[asset_id] = {
            "cue_ids": sorted(cues_by_asset[asset_id]),
            "event_ids": sorted(events_by_asset[asset_id]),
            "score_ids": sorted(scores_by_asset[asset_id]),
            "source_ids": sorted(set(asset.get("source_ids", []))),
            "lineage": deepcopy(lineage),
            "rights_summary": {
                "holder": first_rights.get("holder"),
                "license": first_rights.get("license"),
                "attribution": first_rights.get("attribution"),
            },
        }

    sources = {
        source_id: {
            "provenance": deepcopy(record.get("provenance", {})),
            "parents": deepcopy(record.get("parents", [])),
        }
        for source_id, record in sorted(bank["sources"].items())
    }
    return {"version": 1, "use": bank.get("use"), "assets": assets, "sources": sources}
