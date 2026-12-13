"""Project a bank onto its allowed assets for one use, dropping everything dependent.

Pure: takes parsed documents and returns new ones. File handling lives in export.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from tide.release.closure import AssetDecision

Doc = dict[str, Any]


@dataclass(frozen=True)
class Projection:
    """Result of projecting a review bank for one use."""

    bank: Doc                    # projected bank, `use` set, nothing dangling
    traces: dict[str, Doc]       # traces of kept scenes, by scene id
    included: tuple[str, ...]    # asset ids in the projected bank, sorted
    excluded: tuple[Doc, ...]    # rights.json rows: {asset_id, reason, source_ids, event_ids, score_ids, scene_ids}
    affected_events: tuple[str, ...]  # sorted ids of events dropped or touching an excluded asset
    incomplete_scenes: tuple[str, ...]  # all review scenes when any event was dropped, else the dropped scenes
    dropped: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # dropped keys: events, scores, scenes, ducks ("<profile>:<trigger>"), sources, assets (allowed but orphaned)


def project(bank: Doc, traces: dict[str, Doc], decisions: dict[str, AssetDecision], use: str) -> Projection:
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
    raise NotImplementedError
