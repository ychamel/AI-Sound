"""Standalone renders are distributable only if every contributing asset is pack-cleared."""

from pathlib import Path

import pytest
from bankfx import BankBuilder, rights

from tide.common import TideError
from tide.release.clearance import contributing_assets, pack_clearance


@pytest.fixture
def world(tmp_path: Path):
    b = BankBuilder(tmp_path)
    ok, stem, gameonly, unknown = b.asset("ok"), b.asset("stem"), \
        b.asset("g", rights_=rights(pack="deny")), b.asset("u", rights_=rights(game="unknown", pack="unknown"))
    for name, a in (("ok", ok), ("g", gameonly), ("u", unknown)):
        b.cue(name, a)
    b.event("step", ["ok"]); b.event("mixed", ["ok", "g"]); b.event("sting", ["ok"])
    b.score("causeway", {"score": stem}, stinger="sting")
    b.scene("replay", [("step", ok)], score="causeway")
    b.scene("camp", [("step", ok), ("mixed", gameonly)])
    b.write()
    traces = {s: __import__("json").loads((tmp_path / b.bank["scenes"][s]["trace"]).read_text())
              for s in b.bank["scenes"]}
    return b.bank, traces, {"ok": ok, "stem": stem, "g": gameonly, "u": unknown}


def test_contributing_assets_per_target_kind(world):
    bank, traces, a = world
    assert contributing_assets(bank, traces, "cue:ok") == (a["ok"],)
    assert contributing_assets(bank, traces, "event:mixed") == tuple(sorted({a["ok"], a["g"]}))
    assert contributing_assets(bank, traces, "score:causeway") == tuple(sorted({a["stem"], a["ok"]}))
    assert contributing_assets(bank, traces, "scene:replay") == tuple(sorted({a["ok"], a["stem"]}))


def test_cleared_and_blocked_renders(world):
    bank, traces, a = world
    assert pack_clearance(bank, traces, "scene:replay").cleared
    for target, blocker in (("cue:g", "g"), ("cue:u", "u"), ("event:mixed", "g"), ("scene:camp", "g")):
        c = pack_clearance(bank, traces, target)
        assert not c.cleared and any(a[blocker] in r for r in c.reasons), target


def test_bad_targets(world):
    bank, traces, _ = world
    with pytest.raises(TideError) as err:
        pack_clearance(bank, traces, "cue:nope")
    assert err.value.code == "BAD_REFERENCE"
    with pytest.raises(TideError) as err:
        pack_clearance(bank, traces, "nonsense")
    assert err.value.code == "INVALID_INPUT"
