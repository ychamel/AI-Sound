"""export_bank behaviour on handmade banks: inclusion, exclusion, closure and clean trees."""

import hashlib
import json
from pathlib import Path

import pytest
from bankfx import BankBuilder, rights, tree_files

from tide.common import TideError
from tide.release import export_bank, verify_export

GAME_ONLY = {"game": "allow", "pack": "deny", "license": "Game distribution only, no sample redistribution"}
UNKNOWN = {"game": "unknown", "pack": "unknown"}


def build_world(root: Path) -> dict:
    """ok step + chime, a game-only drone feeding a mixed bed, an unknown-rights crackle."""
    b = BankBuilder(root)
    ids: dict = {}
    ids["step_a"], ids["step_b"] = b.asset("step_a"), b.asset("step_b")
    b.cue("step_a", ids["step_a"]); b.cue("step_b", ids["step_b"])
    ids["chime"] = b.asset("chime"); b.cue("chime", ids["chime"])
    b.event("footstep", ["step_a", "step_b"]); b.event("gate_unlock", ["chime"], bus="foley")
    lic = b.source("licensed_drone", rights_=rights(**GAME_ONLY))
    ids["drone"] = b.asset("drone", sources=[lic]); b.cue("drone", ids["drone"], loop=[0, 4800])
    ids["bed"] = b.asset("bed", inputs=[ids["drone"], ids["step_a"]]); b.cue("bed", ids["bed"], loop=[0, 4800])
    b.event("coast", ["bed"])
    ids["crackle"] = b.asset("crackle", rights_=rights(**UNKNOWN)); b.cue("crackle", ids["crackle"])
    b.event("fire", ["crackle"]); b.event("rain", ["drone"])
    ids["stem"] = b.asset("stem"); b.event("arrival", ["chime"])
    b.score("causeway", {"score": ids["stem"]}, stinger="arrival")
    b.score("dark", {"score": ids["crackle"]})
    b.duck("B", "gate_unlock"); b.duck("B", "fire")
    b.scene("replay", [("footstep", ids["step_a"]), ("gate_unlock", ids["chime"])], score="causeway")
    b.scene("camp", [("footstep", ids["step_a"]), ("fire", ids["crackle"])])
    b.scene("wet", [("rain", ids["drone"])])
    ids["path"] = b.write()
    return ids


def load(p: Path) -> dict:
    return json.loads(p.read_text())


@pytest.fixture
def world(tmp_path: Path):
    src = tmp_path / "review"
    return build_world(src), tmp_path / "out"


def test_game_export_keeps_game_only_and_drops_unknown(world):
    ids, out = world
    res = export_bank(ids["path"], out, "game")
    bank = load(Path(res["bank"]))
    assert bank["use"] == "game"
    assert ids["drone"] in bank["assets"] and ids["bed"] in bank["assets"]
    assert ids["crackle"] not in bank["assets"]
    assert set(bank["events"]) == {"footstep", "gate_unlock", "coast", "rain", "arrival"}
    assert set(bank["scores"]) == {"causeway"} and set(bank["scenes"]) == {"replay", "wet"}
    assert [d["trigger"] for d in bank["mix"]["profiles"]["B"]] == ["gate_unlock"]
    assert res["affected_events"] == ["fire"]
    assert res["included"] == len(bank["assets"]) and res["excluded"] == 1  # crackle only
    # event "fire" is gone: every scene of a full scene bank is incomplete for the game (ARC-010),
    # even "replay" whose trace never names it; only "camp" is also removed (its trace needs fire)
    assert load(Path(res["report"]))["incomplete_scenes"] == ["camp", "replay", "wet"]
    with pytest.raises(TideError) as err:
        verify_export(Path(res["bank"]), "game")
    assert err.value.code == "CHECK_FAILED" and "camp" in err.value.message


def test_pack_export_excludes_game_only_and_its_dependents(world):
    ids, out = world
    res = export_bank(ids["path"], out, "pack")
    bank = load(Path(res["bank"]))
    for gone in ("drone", "bed", "crackle"):
        assert ids[gone] not in bank["assets"]
    assert set(bank["events"]) == {"footstep", "gate_unlock", "arrival"}
    assert set(bank["scenes"]) == {"replay"} and set(bank["scores"]) == {"causeway"}
    assert set(bank["cues"]) == {"step_a", "step_b", "chime"}
    assert sorted(res["affected_events"]) == ["coast", "fire", "rain"]
    assert set(bank["sources"]) == set()  # the licensed drone source is not needed by any kept asset
    files = tree_files(Path(res["bank"]).parent)
    assert files == {"bank.json", "rights.json", "provenance.json", "traces/replay.json",
                     *(a["path"] for a in bank["assets"].values())}
    assert verify_export(Path(res["bank"]), "pack")["use"] == "pack"


def test_rights_report_names_reasons_and_dependents(world):
    ids, out = world
    res = export_bank(ids["path"], out, "pack")
    report = load(Path(res["report"]))
    assert report["version"] == 1 and report["use"] == "pack"
    assert report["bank_sha256"] == hashlib.sha256(Path(res["bank"]).read_bytes()).hexdigest()
    assert report["source_bank_sha256"] == hashlib.sha256(ids["path"].read_bytes()).hexdigest()
    rows = {r["asset_id"]: r for r in report["excluded"]}
    assert set(rows) == {ids["drone"], ids["bed"], ids["crackle"]}
    assert rows[ids["drone"]]["reason"].startswith("RIGHTS_DENY")
    assert rows[ids["bed"]]["reason"].startswith("INPUT_EXCLUDED")
    assert rows[ids["drone"]]["event_ids"] == ["rain"] and rows[ids["drone"]]["scene_ids"] == ["wet"]
    assert rows[ids["crackle"]]["score_ids"] == ["dark"]
    assert rows[ids["crackle"]]["scene_ids"] == ["camp"]
    assert sorted(report["included"]) == sorted(load(Path(res["bank"]))["assets"])
    assert report["incomplete_scenes"] == ["camp", "replay", "wet"]


def test_exported_audio_is_byte_identical_and_review_bank_untouched(world):
    ids, out = world
    before = {p: p.read_bytes() for p in ids["path"].parent.rglob("*") if p.is_file()}
    res = export_bank(ids["path"], out, "game")
    root = Path(res["bank"]).parent
    for a in load(Path(res["bank"]))["assets"].values():
        assert (root / a["path"]).read_bytes() == (ids["path"].parent / a["path"]).read_bytes()
    assert before == {p: p.read_bytes() for p in ids["path"].parent.rglob("*") if p.is_file()}


def test_export_is_deterministic(world):
    ids, out = world
    first = {p.relative_to(out): p.read_bytes() for p in (Path(export_bank(ids["path"], out, "pack")["bank"]).parent).rglob("*") if p.is_file()}
    second = {p.relative_to(out): p.read_bytes() for p in (Path(export_bank(ids["path"], out, "pack")["bank"]).parent).rglob("*") if p.is_file()}
    assert first == second


def test_successive_export_leaves_no_stale_files(world):
    ids, out = world
    game_root = Path(export_bank(ids["path"], out, "game")["bank"]).parent
    assert (game_root / load(game_root / "bank.json")["assets"][ids["drone"]]["path"]).exists()
    bank = load(ids["path"])
    bank["sources"] = {k: dict(v, provenance=dict(v["provenance"], rights=rights(game="deny", pack="deny")))
                       for k, v in bank["sources"].items()}
    ids["path"].write_text(json.dumps(bank))
    export_bank(ids["path"], out, "game")
    assert not (game_root / f"audio/{ids['drone']}.wav").exists()
    assert not (game_root / f"audio/{ids['bed']}.wav").exists()
    assert set(tree_files(game_root)) == {"bank.json", "rights.json", "provenance.json", "traces/replay.json",
                                          *(a["path"] for a in load(game_root / "bank.json")["assets"].values())}


def test_pack_export_does_not_disturb_game_export(world):
    ids, out = world
    game = Path(export_bank(ids["path"], out, "game")["bank"]).parent
    snapshot = {p: p.read_bytes() for p in game.rglob("*") if p.is_file()}
    export_bank(ids["path"], out, "pack")
    assert snapshot == {p: p.read_bytes() for p in game.rglob("*") if p.is_file()}


def test_all_unresolved_raises_rights_blocked_and_writes_report_only(tmp_path: Path):
    b = BankBuilder(tmp_path / "review")
    a = b.asset("x", rights_=rights(**UNKNOWN)); b.cue("x", a); b.event("e", ["x"])
    path = b.write()
    with pytest.raises(TideError) as err:
        export_bank(path, tmp_path / "out", "game")
    assert err.value.code == "RIGHTS_BLOCKED"
    root = tmp_path / "out" / "exports" / "game"
    assert tree_files(root) == {"rights.json"} and err.value.path == str(root / "rights.json")
    report = load(root / "rights.json")
    assert [r["asset_id"] for r in report["excluded"]] == [a] and report["included"] == []


def test_corrupt_review_audio_is_an_error(world):
    ids, out = world
    bank = load(ids["path"])
    victim = ids["path"].parent / bank["assets"][ids["chime"]]["path"]
    victim.write_bytes(victim.read_bytes() + b"\0\0")
    with pytest.raises(TideError) as err:
        export_bank(ids["path"], out, "game")
    assert err.value.code == "INVALID_DOCUMENT" and ids["chime"] in err.value.path


def test_unknown_use_rejected(world):
    ids, out = world
    with pytest.raises(TideError) as err:
        export_bank(ids["path"], out, "review")
    assert err.value.code == "INVALID_INPUT"


def test_attributions_and_provenance_are_exported(tmp_path: Path):
    b = BankBuilder(tmp_path / "review")
    s = b.source("field", rights_=rights(attribution="Field recording by A. Person, CC-BY"))
    a = b.asset("a", sources=[s]); b.cue("a", a)
    res = export_bank(b.write(), tmp_path / "out", "pack")
    root = Path(res["bank"]).parent
    assert load(root / "rights.json")["attributions"] == ["Field recording by A. Person, CC-BY"]
    prov = load(root / "provenance.json")
    assert prov["assets"][a]["cue_ids"] == ["a"] and prov["assets"][a]["source_ids"] == [s]
    assert s in prov["sources"]


@pytest.mark.parametrize("live_only", ["gull", "gate_motion"])
def test_excluded_live_only_event_fails_game_even_with_intact_trace(tmp_path: Path, live_only: str):
    b = BankBuilder(tmp_path / "review")
    step, live = b.asset("step"), b.asset(live_only, rights_=rights(**UNKNOWN))
    b.cue("step", step); b.cue(live_only, live)
    b.event("footstep", ["step"]); b.event(live_only, [live_only])
    b.scene("replay", [("footstep", step)])  # trace never names the live-only event
    res = export_bank(b.write(), tmp_path / "out", "game")
    bank = load(Path(res["bank"]))
    assert "replay" in bank["scenes"] and live_only not in bank["events"]
    assert load(Path(res["report"]))["incomplete_scenes"] == ["replay"]
    with pytest.raises(TideError) as err:
        verify_export(Path(res["bank"]), "game")
    assert err.value.code == "CHECK_FAILED" and "replay" in err.value.message
