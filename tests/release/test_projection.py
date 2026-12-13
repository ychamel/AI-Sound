"""Exercise bank projection independently of rights evaluation and export I/O."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
from bankfx import BankBuilder

from tide.release.closure import AssetDecision, Reason
from tide.release.projection import Doc, project


def decisions(builder: BankBuilder, *denied: str) -> dict[str, AssetDecision]:
    reasons = (
        Reason("RIGHTS_DENY", "restricted"),
        Reason("EVIDENCE_MISSING", "no proof"),
    )
    return {
        key: AssetDecision(
            key,
            key not in denied,
            reasons if key in denied else (),
            tuple(asset["source_ids"]),
        )
        for key, asset in builder.bank["assets"].items()
    }


def traces(builder: BankBuilder) -> dict[str, Doc]:
    return {
        key: json.loads((builder.root / scene["trace"]).read_text(encoding="utf-8"))
        for key, scene in builder.bank["scenes"].items()
    }


def test_live_event_loss_preserves_replay_and_independent_cues(tmp_path: Path) -> None:
    b = BankBuilder(tmp_path)
    parent = b.source("parent")
    child = b.source("child", parents=[parent])
    unused = b.source("unused")
    step = b.asset("step", [child])
    live = b.asset("live", [unused])
    other = b.asset("other")
    b.event("walk", [b.cue("step", step)])
    b.event("gull", [b.cue("call", live), b.cue("wing", other)])
    for profile in ("B", "A"):
        b.duck(profile, "gull")
        b.duck(profile, "walk")
    b.scene("replay", [("walk", step)])
    original = deepcopy(b.bank)
    review = traces(b)
    result = project(b.bank, review, decisions(b, live), "game")
    assert result.incomplete_scenes == ("replay",)
    assert result.bank["scenes"] == original["scenes"]
    assert result.traces == review
    assert result.bank["use"] == "game"
    assert result.included == tuple(sorted([step, other]))
    assert set(result.bank["sources"]) == {parent, child}
    assert set(result.bank["cues"]) == {"step", "wing"}
    assert set(result.bank["events"]) == {"walk"}
    assert result.dropped["sources"] == (unused,)
    assert result.dropped["ducks"] == ("A:gull", "B:gull")
    for rules in result.bank["mix"]["profiles"].values():
        assert [rule["trigger"] for rule in rules] == ["walk"]
    result.traces["replay"]["plays"].clear()
    result.bank["events"]["walk"]["takes"].clear()
    assert review == traces(b)
    assert b.bank == original


def test_stinger_cascade_and_direct_usage_report(tmp_path: Path) -> None:
    b = BankBuilder(tmp_path)
    sources = sorted([b.source("first"), b.source("second")], reverse=True)
    bad = b.asset("bad", sources)
    stem = b.asset("stem")
    good = b.asset("good")
    b.cue("ok", good)
    b.cue("restricted", bad)
    b.event("start", ["ok"], start="restricted")
    b.event("release", ["ok"], release="restricted")
    b.event("play", ["ok"])
    b.score("music", {"bed": stem}, stinger="start")
    b.score("direct", {"bed": bad})
    b.scene("music_only", [], "music")
    b.scene("action", [])
    b.scene("decision", [])
    b.scene("silent", [])
    b.scene("asset", [("play", bad)])
    b.scene("skipped", [("release", good)])
    review = traces(b)
    review["action"]["actions"] = [{"op": "play", "event_id": "start"}]
    review["decision"]["decisions"] = [{"stinger_event_id": "release"}]
    review["skipped"]["plays"][0]["status"] = "cooldown"
    result = project(b.bank, review, decisions(b, bad), "pack")
    assert result.affected_events == ("release", "start")
    assert result.dropped["scores"] == ("direct", "music")
    assert result.dropped["assets"] == (stem,)
    assert set(result.traces) == set(result.bank["scenes"]) == {"silent"}
    assert result.incomplete_scenes == tuple(sorted(review))
    assert result.excluded == (
        {
            "asset_id": bad,
            "source_ids": sorted(sources),
            "event_ids": ["release", "start"],
            "scene_ids": ["action", "asset", "decision", "skipped"],
            "score_ids": ["direct"],
            "reason": "RIGHTS_DENY: restricted; EVIDENCE_MISSING: no proof",
        },
    )


def test_missing_references_do_not_manufacture_exclusions(tmp_path: Path) -> None:
    b = BankBuilder(tmp_path)
    undecided = b.asset("undecided")
    b.cue("unknown", undecided)
    b.event("missing", [b.cue("dangling", "absent")])
    b.event("broken", ["no_cue"])
    result = project(
        b.bank, {}, {"absent": AssetDecision("absent", True, (), ())}, "pack"
    )
    assert result.bank["cues"] == {}
    assert result.affected_events == ("broken", "missing")
    assert not result.excluded and not result.included


def test_only_broken_scenes_incomplete_when_events_intact(tmp_path: Path) -> None:
    b = BankBuilder(tmp_path)
    stem, denied, orphan = b.asset("stem"), b.asset("bad"), b.asset("unused")
    b.score("full", {"one": stem, "two": denied})
    b.score("solo", {"one": stem})
    b.scene("lost", [], "full")
    b.scene("ok", [], "solo")
    b.scene("orphan", [])
    review = traces(b)
    review["orphan"]["plays"] = [{"asset_id": orphan}]
    result = project(b.bank, review, decisions(b, denied), "pack")
    assert result.included == (stem,)
    assert result.dropped["assets"] == (orphan,)
    assert result.incomplete_scenes == ("lost", "orphan")
    assert set(result.traces) == {"ok"}


@pytest.mark.parametrize("count", [0, 2])
def test_no_surviving_assets(tmp_path: Path, count: int) -> None:
    b = BankBuilder(tmp_path)
    assets = [b.asset(str(i)) for i in range(count)]
    for key in assets:
        b.cue(key, key)
    result = project(b.bank, {}, decisions(b, *assets), "game")
    assert result.included == result.dropped["assets"] == ()
    assert result.bank["assets"] == result.bank["cues"] == {}
    assert [row["asset_id"] for row in result.excluded] == sorted(assets)


@pytest.mark.parametrize("auxiliary", ["start", "release"])
def test_pack_denied_start_or_release_cue_suppresses_event_and_scene(
    tmp_path: Path, auxiliary: str
) -> None:
    b = BankBuilder(tmp_path)
    body = b.asset("body")
    denied = b.asset("denied")
    b.cue("body-cue", body)
    b.cue("aux-cue", denied)
    b.event("whoosh", ["body-cue"], **{auxiliary: "aux-cue"})
    b.scene("windy", [("whoosh", body)])
    result = project(b.bank, traces(b), decisions(b, denied), "pack")
    assert result.affected_events == ("whoosh",)
    assert "whoosh" not in result.bank["events"]
    assert "windy" not in result.bank["scenes"]
    assert result.excluded[0]["event_ids"] == ["whoosh"]
    assert result.excluded[0]["scene_ids"] == ["windy"]
