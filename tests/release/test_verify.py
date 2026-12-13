"""verify_export must catch every way an export tree can be wrong."""

import json
import shutil
from pathlib import Path

import pytest

from bankfx import BankBuilder, rights
from tide.common import TideError
from tide.release import export_bank, verify_export


@pytest.fixture
def export(tmp_path: Path):
    b = BankBuilder(tmp_path / "review")
    a = b.asset("a"); loop = b.asset("loop"); b.cue("a", a); b.cue("loop", loop, loop=[0, 4800])
    b.event("e", ["a"]); b.event("bed", ["loop"])
    b.scene("replay", [("e", a)])
    res = export_bank(b.write(), tmp_path / "out", "game")
    root = Path(res["bank"]).parent
    return root, a, loop


def fails(root: Path, use: str = "game") -> TideError:
    with pytest.raises(TideError) as err:
        verify_export(root / "bank.json", use)
    assert err.value.code == "CHECK_FAILED"
    return err.value


def edit_bank(root: Path, fn) -> None:
    doc = json.loads((root / "bank.json").read_text())
    fn(doc)
    (root / "bank.json").write_text(json.dumps(doc, sort_keys=True))


def test_clean_export_verifies(export):
    root, a, loop = export
    assert verify_export(root / "bank.json", "game") == {"valid": True, "assets": 2, "use": "game"}


def test_wrong_use_label_fails(export):
    assert "use" in fails(export[0], "pack").message


def test_leaked_file_fails_with_its_path(export):
    root, *_ = export
    (root / "audio" / "leak.wav").write_bytes(b"x")
    assert "leak.wav" in fails(root).path + fails(root).message


def test_missing_and_altered_audio_fail(export):
    root, a, _ = export
    wav = root / f"audio/{a}.wav"
    data = wav.read_bytes()
    wav.write_bytes(data[:-4] + b"\x01\x02\x03\x04")
    assert a in fails(root).path + fails(root).message
    wav.unlink()
    assert a in fails(root).path + fails(root).message


def test_dangling_references_fail(export):
    root, *_ = export
    edit_bank(root, lambda d: d["cues"]["a"].update(asset_id="0" * 64))
    assert "cues/a" in fails(root).path


def test_loop_out_of_bounds_fails(export):
    root, a, loop = export
    edit_bank(root, lambda d: d["cues"]["loop"].update(loop=[0, 4801]))
    assert "cues/loop" in fails(root).path


def test_stale_rights_report_fails(export):
    root, *_ = export
    edit_bank(root, lambda d: d.update(project_id="changed"))
    assert "bank_sha256" in fails(root).message + fails(root).path


def test_lineage_that_no_longer_allows_use_fails(export):
    root, a, _ = export

    def deny(doc):
        doc["assets"][a]["lineage"][0]["rights"]["game"] = "deny"

    edit_bank(root, deny)
    # keep rights.json consistent with the edited bank so the closure check is what trips
    from tide.release import bankio
    rep = json.loads((root / "rights.json").read_text())
    rep["bank_sha256"] = bankio.sha256_file(root / "bank.json")
    (root / "rights.json").write_text(json.dumps(rep))
    assert "RIGHTS_DENY" in fails(root).message


def test_hard_clipping_fails(tmp_path: Path):
    b = BankBuilder(tmp_path / "review")
    a = b.asset("clip", samples=[32767] * 4800); b.cue("clip", a)
    root = Path(export_bank(b.write(), tmp_path / "out", "pack")["bank"]).parent
    assert "clip" in fails(root, "pack").message.lower()


def test_incomplete_game_scene_fails_game_but_not_pack(tmp_path: Path):
    b = BankBuilder(tmp_path / "review")
    ok = b.asset("ok"); bad = b.asset("bad", rights_=rights(game="allow", pack="deny"))
    b.cue("ok", ok); b.cue("bad", bad); b.event("ok", ["ok"]); b.event("live_only", ["bad"])
    b.scene("full", [("ok", ok), ("live_only", bad)])
    out = tmp_path / "out"
    pack = Path(export_bank(b.write(), out, "pack")["bank"]).parent
    assert verify_export(pack / "bank.json", "pack")["valid"]
    bank = json.loads((tmp_path / "review/bank.json").read_text())
    for a in bank["assets"].values():  # make the game use lose the live-only dependency
        a["lineage"][0]["rights"]["game"] = "deny" if a["sha256"] == bad else "allow"
    (tmp_path / "review/bank.json").write_text(json.dumps(bank))
    game = Path(export_bank(tmp_path / "review/bank.json", out, "game")["bank"]).parent
    assert "full" in fails(game).message
