"""Project a bank onto its allowed assets for one use, dropping everything dependent.

Pure: takes parsed documents and returns new ones. File handling lives in export.py.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from tide.release.closure import AssetDecision

Doc = dict[str, Any]


@dataclass(frozen=True)
class Projection:
    """Result of projecting a review bank for one use."""

    bank: Doc  # projected bank, `use` set, nothing dangling
    traces: dict[str, Doc]  # traces of kept scenes, by scene id
    included: tuple[str, ...]  # asset ids in the projected bank, sorted
    excluded: tuple[
        Doc, ...
    ]  # rights.json rows: {asset_id, reason, source_ids, event_ids, score_ids, scene_ids}
    affected_events: tuple[
        str, ...
    ]  # sorted ids of events dropped or touching an excluded asset
    incomplete_scenes: tuple[
        str, ...
    ]  # all review scenes when any event was dropped, else the dropped scenes
    dropped: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # dropped keys: events, scores, scenes, ducks ("<profile>:<trigger>"), sources, assets (allowed but orphaned)


def project(
    bank: Doc, traces: dict[str, Doc], decisions: dict[str, AssetDecision], use: str
) -> Projection:
    """Keep allowed assets and every root that still resolves; drop the rest.

    Rules (rights.v1.md "Release decision"):
    - cue kept iff its asset is allowed; cues are independent roots, kept even if an
      event that used them is dropped;
    - event dropped if any take cue, `start_cue_id` or `release_cue_id` is not kept;
    - score dropped if any stem asset is not kept or a transition `stinger_event_id`
      is not a kept event;
    - scene dropped if its music score is dropped, or its trace (traces[scene_id]) has a
      play/decision/action naming a dropped event, an excluded asset, or a dropped score;
    - duck rules in mix.profiles dropped when `trigger` is not a kept event;
    - assets kept only if a kept cue or kept score stem uses them; sources kept only if
      a kept asset's `source_ids` or an ancestor through `parents` needs them;
    - a scene bank carries the full live event set, so when ANY review-bank event is dropped
      (even one no trace action names, e.g. a live-only `gull`) every scene of the review
      bank is incomplete (ARC-010) and listed in `incomplete_scenes`; such a scene is only
      removed from `scenes` when its own trace/music references break (previous rule);
    - bank.json `scenes[*].trace`/`trace_sha256` untouched for kept scenes; dropped scenes
      removed from `scenes` and from the returned traces; `use` replaces bank["use"].
    excluded[*].event_ids/score_ids/scene_ids list the roots that directly used that
    asset (event through any take/start/release cue, score through a stem, scene through
    a trace play's asset_id or one of those events). `reason` is the joined Reason.text()
    of the decision. Unrelated roots are preserved exactly. Input is not mutated.
    """
    allowed = {
        key for key in bank["assets"] if key in decisions and decisions[key].allowed
    }
    rows = {
        key: _exclusion(decisions[key])
        for key in sorted(bank["assets"])
        if key in decisions and not decisions[key].allowed
    }
    cues = {
        key: cue for key, cue in bank["cues"].items() if cue.get("asset_id") in allowed
    }
    included = {cue["asset_id"] for cue in cues.values()}

    events = {}
    event_exclusions: dict[str, set[str]] = {}
    for key, event in bank["events"].items():
        refs = [take.get("cue_id") for take in event.get("takes", [])]
        refs.extend(
            event[field]
            for field in ("start_cue_id", "release_cue_id")
            if field in event
        )
        if refs and all(ref in cues for ref in refs):
            events[key] = event
        denied = {
            bank["cues"][ref].get("asset_id") for ref in refs if ref in bank["cues"]
        } & rows.keys()
        for asset in denied:
            rows[asset]["event_ids"].append(key)
        event_exclusions[key] = denied

    scores = {}
    for key, score in bank["scores"].items():
        stems = {stem.get("asset_id") for stem in score["stems"].values()}
        for asset in stems & rows.keys():
            rows[asset]["score_ids"].append(key)
        if stems <= allowed and all(
            transition.get("stinger_event_id") is None
            or transition["stinger_event_id"] in events
            for transition in score["transitions"]
        ):
            scores[key] = score
            included.update(stems)

    scenes = {}
    for key, scene in bank["scenes"].items():
        if key not in traces:
            continue
        trace = traces[key]
        event_ids, assets, score_ids = _scene_refs(scene, trace)
        denied = assets & rows.keys()
        for event_id in event_ids:
            denied.update(event_exclusions.get(event_id, set()))
        for asset in denied:
            rows[asset]["scene_ids"].append(key)
        if (
            event_ids <= events.keys()
            and assets <= included
            and score_ids <= scores.keys()
        ):
            scenes[key] = scene

    assets_kept = {
        key: asset for key, asset in bank["assets"].items() if key in included
    }
    sources = _sources(bank["sources"], assets_kept)
    projected = dict(
        bank,
        cues=cues,
        events=events,
        scores=scores,
        scenes=scenes,
        assets=assets_kept,
        sources=sources,
        use=use,
    )
    dropped = {
        field: tuple(sorted(bank[field].keys() - projected[field].keys()))
        for field in ("events", "scores", "scenes", "sources")
    }
    dropped["assets"] = tuple(sorted(allowed - included))
    output = deepcopy(projected)
    dropped["ducks"] = _prune_ducks(output["mix"]["profiles"], events)
    for row in rows.values():
        for column in ("event_ids", "score_ids", "scene_ids"):
            row[column].sort()

    # Every event touching a denied asset has at least one unavailable cue.
    return Projection(
        bank=output,
        traces=deepcopy({key: traces[key] for key in scenes}),
        included=tuple(sorted(included)),
        excluded=tuple(rows.values()),
        affected_events=dropped["events"],
        incomplete_scenes=tuple(sorted(bank["scenes"]))
        if dropped["events"]
        else dropped["scenes"],
        dropped=dropped,
    )


def _exclusion(decision: AssetDecision) -> Doc:
    """Start a report row before collecting direct references from review roots."""
    return {
        "asset_id": decision.asset_id,
        "reason": "; ".join(reason.text() for reason in decision.reasons),
        "source_ids": sorted(decision.source_ids),
        "event_ids": [],
        "score_ids": [],
        "scene_ids": [],
    }


def _scene_refs(scene: Doc, trace: Doc) -> tuple[set[str], set[str], set[str]]:
    """Collect references even when a play was suppressed at runtime."""
    plays = trace.get("plays", [])
    actions = [
        action for action in trace.get("actions", []) if action.get("op") == "play"
    ]
    decisions = trace.get("decisions", [])
    events = {row["event_id"] for row in plays + actions if "event_id" in row}
    events.update(
        row["stinger_event_id"] for row in decisions if row.get("stinger_event_id")
    )
    assets = {row["asset_id"] for row in plays if row.get("asset_id")}
    scores = {doc["music"]["score_id"] for doc in (scene, trace) if doc.get("music")}
    scores.update(
        row["score_id"] for row in plays + actions + decisions if row.get("score_id")
    )
    return events, assets, scores


def _sources(records: Doc, assets: Doc) -> Doc:
    """Walk native parents once, including shared ancestors."""
    pending = [key for asset in assets.values() for key in asset["source_ids"]]
    kept: Doc = {}
    while pending:
        key = pending.pop()
        if key not in kept:
            kept[key] = records[key]
            pending.extend(records[key]["parents"])
    return kept


def _prune_ducks(profiles: Doc, events: Doc) -> tuple[str, ...]:
    """Filter the copied profiles without changing the order of surviving rules."""
    removed = []
    for profile, rules in profiles.items():
        profiles[profile] = []
        for rule in rules:
            if rule["trigger"] in events:
                profiles[profile].append(rule)
            else:
                removed.append(f"{profile}:{rule['trigger']}")
    return tuple(sorted(removed))
