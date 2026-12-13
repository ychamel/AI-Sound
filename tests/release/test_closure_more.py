"""Failure details, dependency ordering and evidence boundaries for rights closure."""

import pytest
from bankfx import BankBuilder, contribution, rights

from tide.common import TideError
from tide.release.closure import (
    EVIDENCE_MISSING,
    INPUT_EXCLUDED,
    MODEL_UNVERIFIED,
    RIGHTS_DENY,
    RIGHTS_UNKNOWN,
    decide_assets,
)


def test_multiple_causes_and_shared_ancestor(tmp_path):
    builder = BankBuilder(tmp_path)
    denied = builder.source("denied", rights_=rights(pack="deny"))
    left = builder.source("left", parents=[denied])
    right = builder.source("right", parents=[denied])
    part = contribution(
        "model",
        [left, right],
        rights(pack="unknown", evidence=["ok", " "]),
        model="m",
        revision="r",
        prompt="p",
        seed=True,
    )
    asset = builder.asset("derived", lineage=[part, part])
    decision = decide_assets(builder.bank, "pack")[asset]
    assert not decision.allowed
    assert [reason.code for reason in decision.reasons] == [
        RIGHTS_UNKNOWN,
        EVIDENCE_MISSING,
        MODEL_UNVERIFIED,
        RIGHTS_DENY,
    ]
    assert decision.reasons[-1].source_ids == (denied,)
    assert decision.source_ids == tuple(sorted([left, right, denied]))


def test_allow_requires_nonblank_holder(tmp_path):
    builder = BankBuilder(tmp_path)
    asset = builder.asset("blank", rights_=rights(holder=" \t "))
    assert [r.code for r in decide_assets(builder.bank, "game")[asset].reasons] == [
        EVIDENCE_MISSING
    ]


def test_document_hash_is_evidence_only(tmp_path):
    builder = BankBuilder(tmp_path)
    asset = builder.asset("original", inputs=["d" * 64])
    decision = decide_assets(builder.bank, "game")[asset]
    assert decision.allowed and decision.source_ids == ()


def test_long_chain_with_shared_inputs(tmp_path):
    builder = BankBuilder(tmp_path)
    denied = builder.source("denied", rights_=rights(game="deny"))
    allowed = builder.source("allowed")
    assets = builder.bank["assets"]
    for i in reversed(range(200)):
        inputs = [str(j) for j in range(max(0, i - 2), i)] or [allowed, denied]
        assets[str(i)] = {"lineage": [contribution(input_hashes=inputs)]}
    decisions = decide_assets(builder.bank, "game")
    assert len(decisions) == 200
    last = decisions["199"]
    assert last.source_ids == tuple(sorted([allowed, denied]))
    assert [reason.code for reason in last.reasons] == [INPUT_EXCLUDED, INPUT_EXCLUDED]
    assert all(reason.source_ids == (denied,) for reason in last.reasons)


@pytest.mark.parametrize("size", [1, 2])
def test_asset_cycles_identify_participant(size):
    assets = {
        str(i): {"lineage": [contribution(input_hashes=[str((i + 1) % size)])]}
        for i in range(size)
    }
    with pytest.raises(TideError) as exc:
        decide_assets({"sources": {}, "assets": assets}, "game")
    assert exc.value.code == "INVALID_DOCUMENT"
    assert exc.value.path in {f"bank.json#/assets/{aid}" for aid in assets}


def test_absent_permission_and_invalid_evidence(tmp_path):
    builder = BankBuilder(tmp_path)
    terms = rights()
    del terms["pack"]
    terms["evidence"] = "statement"
    asset = builder.asset("incomplete", rights_=terms)
    reasons = decide_assets(builder.bank, "pack")[asset].reasons
    assert [reason.code for reason in reasons] == [RIGHTS_UNKNOWN, EVIDENCE_MISSING]


def test_model_source_with_zero_seed(tmp_path):
    builder = BankBuilder(tmp_path)
    source = builder.source(
        "generated", kind="model", model="m", revision="r", prompt="p", seed=0
    )
    asset = builder.asset("render", inputs=[source])
    decision = decide_assets(builder.bank, "game")[asset]
    assert decision.allowed and decision.source_ids == (source,)
