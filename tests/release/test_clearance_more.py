"""Additional pack-clearance coverage for scene dependencies."""

import json
from pathlib import Path

import pytest
from bankfx import BankBuilder, rights

from tide.common import TideError
from tide.release.clearance import contributing_assets, pack_clearance


def _traces(root: Path, bank: dict) -> dict[str, dict]:
    return {
        scene_id: json.loads((root / scene["trace"]).read_text(encoding="utf-8"))
        for scene_id, scene in bank["scenes"].items()
    }


def test_scene_is_blocked_by_transition_stinger_assets(tmp_path: Path):
    builder = BankBuilder(tmp_path)
    stinger_asset = builder.asset("pack-denied-stinger", rights_=rights(pack="deny"))
    builder.cue("sting-cue", stinger_asset)
    builder.event("sting", ["sting-cue"])
    builder.score("quiet-score", {}, stinger="sting")
    builder.scene("quiet-scene", [], score="quiet-score")
    traces = _traces(tmp_path, builder.bank)

    assert contributing_assets(builder.bank, traces, "scene:quiet-scene") == (
        stinger_asset,
    )
    clearance = pack_clearance(builder.bank, traces, "scene:quiet-scene")
    assert not clearance.cleared
    assert any(reason.startswith(f"{stinger_asset}: ") for reason in clearance.reasons)


def test_derived_asset_inherits_unknown_pack_rights(tmp_path: Path):
    builder = BankBuilder(tmp_path)
    unknown = builder.asset("unknown-input", rights_=rights(pack="unknown"))
    derived = builder.asset("derived-output", inputs=[unknown])
    builder.cue("derived-cue", derived)

    clearance = pack_clearance(builder.bank, {}, "cue:derived-cue")

    assert not clearance.cleared
    assert clearance.asset_ids == (derived,)
    assert any(
        reason.startswith(f"{derived}: INPUT_EXCLUDED:") for reason in clearance.reasons
    )


def test_scene_with_empty_score_has_no_contributing_assets(tmp_path: Path):
    builder = BankBuilder(tmp_path)
    builder.score("empty-score", {})
    builder.scene("silent-scene", [], score="empty-score")
    traces = _traces(tmp_path, builder.bank)

    assert contributing_assets(builder.bank, traces, "scene:silent-scene") == ()
    assert pack_clearance(builder.bank, traces, "scene:silent-scene").cleared


def test_unknown_scene_id_has_target_path(tmp_path: Path):
    builder = BankBuilder(tmp_path)

    with pytest.raises(TideError) as err:
        pack_clearance(builder.bank, {}, "scene:missing")

    assert err.value.code == "BAD_REFERENCE"
    assert err.value.path == "target"


@pytest.mark.parametrize("auxiliary", ["start", "release"])
def test_scene_is_blocked_by_pack_denied_start_or_release_cue(
    tmp_path: Path, auxiliary: str
):
    builder = BankBuilder(tmp_path)
    body = builder.asset("body")
    denied = builder.asset("pack-denied-aux", rights_=rights(pack="deny"))
    builder.cue("body-cue", body)
    builder.cue("aux-cue", denied)
    builder.event("whoosh", ["body-cue"], **{auxiliary: "aux-cue"})
    builder.scene("windy", [("whoosh", body)])
    traces = _traces(tmp_path, builder.bank)

    assert contributing_assets(builder.bank, traces, "scene:windy") == tuple(
        sorted([body, denied])
    )
    clearance = pack_clearance(builder.bank, traces, "scene:windy")
    assert not clearance.cleared
    assert any(reason.startswith(f"{denied}: ") for reason in clearance.reasons)
