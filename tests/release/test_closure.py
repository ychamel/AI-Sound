"""Rights closure: per-use decisions, transitive inputs, derived assets, malformed lineage."""

from pathlib import Path

import pytest
from bankfx import BankBuilder, contribution, rights

from tide.common import TideError
from tide.release.closure import (
    EVIDENCE_MISSING,
    INPUT_EXCLUDED,
    LINEAGE_MISSING,
    LINEAGE_UNRESOLVED,
    MODEL_UNVERIFIED,
    RIGHTS_DENY,
    RIGHTS_UNKNOWN,
    decide_assets,
)


def codes(decision):
    return {r.code for r in decision.reasons}


def test_original_work_allowed_for_both_uses(tmp_path: Path):
    b = BankBuilder(tmp_path)
    a = b.asset("orig")
    for use in ("game", "pack"):
        d = decide_assets(b.bank, use)[a]
        assert d.allowed and d.reasons == ()


def test_game_only_asset_is_not_inferred_for_pack(tmp_path: Path):
    b = BankBuilder(tmp_path)
    a = b.asset("g", rights_=rights(game="allow", pack="deny"))
    assert decide_assets(b.bank, "game")[a].allowed
    d = decide_assets(b.bank, "pack")[a]
    assert not d.allowed and codes(d) == {RIGHTS_DENY}


def test_unknown_rights_excluded_from_both(tmp_path: Path):
    b = BankBuilder(tmp_path)
    a = b.asset("u", rights_=rights(game="unknown", pack="unknown"))
    for use in ("game", "pack"):
        assert codes(decide_assets(b.bank, use)[a]) == {RIGHTS_UNKNOWN}


@pytest.mark.parametrize("bad", [rights(evidence=[]), rights(holder=""), rights(license="  ")])
def test_allow_without_holder_license_or_evidence_is_excluded(tmp_path: Path, bad):
    b = BankBuilder(tmp_path)
    a = b.asset("e", rights_=bad)
    assert codes(decide_assets(b.bank, "game")[a]) == {EVIDENCE_MISSING}


def test_empty_lineage_is_excluded(tmp_path: Path):
    b = BankBuilder(tmp_path)
    a = b.asset("nolineage", lineage=[])
    assert codes(decide_assets(b.bank, "game")[a]) == {LINEAGE_MISSING}


def test_native_source_rights_apply_through_ancestors(tmp_path: Path):
    b = BankBuilder(tmp_path)
    parent = b.source("parent", rights_=rights(game="allow", pack="deny"))
    child = b.source("child", parents=[parent])
    a = b.asset("derived", sources=[child])
    assert decide_assets(b.bank, "game")[a].allowed
    d = decide_assets(b.bank, "pack")[a]
    assert not d.allowed and RIGHTS_DENY in codes(d)
    assert set(d.source_ids) == {parent, child}


def test_derived_mixed_asset_inherits_exclusion_from_input_asset(tmp_path: Path):
    b = BankBuilder(tmp_path)
    ok = b.asset("ok")
    unknown = b.asset("unknown", rights_=rights(game="unknown", pack="unknown"))
    mixed = b.asset("mixed", inputs=[ok, unknown])
    both_ok = b.asset("mix_of_allowed", inputs=[ok])
    dec = decide_assets(b.bank, "game")
    assert not dec[mixed].allowed and INPUT_EXCLUDED in codes(dec[mixed])
    assert dec[both_ok].allowed and dec[ok].allowed and not dec[unknown].allowed


def test_game_only_input_makes_mix_game_only(tmp_path: Path):
    b = BankBuilder(tmp_path)
    g = b.source("licensed", rights_=rights(game="allow", pack="deny", license="Game distribution only"))
    mixed = b.asset("mixed", sources=[g])
    assert decide_assets(b.bank, "game")[mixed].allowed
    assert not decide_assets(b.bank, "pack")[mixed].allowed


def test_asset_naming_missing_source_is_unresolved_not_an_error(tmp_path: Path):
    b = BankBuilder(tmp_path)
    a = b.asset("lost", sources=["f" * 64])
    assert codes(decide_assets(b.bank, "game")[a]) == {LINEAGE_UNRESOLVED}


def test_model_contribution_needs_revision_prompt_seed_and_model(tmp_path: Path):
    b = BankBuilder(tmp_path)
    bare = b.asset("bare", lineage=[contribution("model")])
    full = b.asset("full", lineage=[contribution("model", model="m", revision="r1", prompt="p", seed=3)],
                   samples=[1, 2, 3, 4] * 100)
    dec = decide_assets(b.bank, "game")
    assert codes(dec[bare]) == {MODEL_UNVERIFIED}
    assert dec[full].allowed


def test_dangling_parent_and_cycles_raise_with_paths(tmp_path: Path):
    b = BankBuilder(tmp_path)
    b.source("a", parents=["e" * 64])
    with pytest.raises(TideError) as err:
        decide_assets(b.bank, "game")
    assert err.value.code == "BAD_REFERENCE" and "/parents/0" in err.value.path

    b = BankBuilder(tmp_path / "cyc")
    s1, s2 = b.source("x"), b.source("y")
    b.bank["sources"][s1]["parents"] = [s2]
    b.bank["sources"][s2]["parents"] = [s1]
    with pytest.raises(TideError) as err:
        decide_assets(b.bank, "game")
    assert err.value.code == "INVALID_DOCUMENT"


def test_unknown_use_rejected(tmp_path: Path):
    with pytest.raises(TideError) as err:
        decide_assets(BankBuilder(tmp_path).bank, "review")
    assert err.value.code == "INVALID_INPUT"
