"""Additional path-specific failure coverage for verify_export."""

from __future__ import annotations

import copy
import hashlib
import json
import struct
from pathlib import Path

import pytest
from bankfx import BankBuilder

from tide.common import TideError
from tide.release import export_bank, verify_export


def make_export(root: Path, samples: list[int] | None = None) -> tuple[Path, str, str]:
    builder = BankBuilder(root / "review")
    main_asset = builder.asset("main", samples=samples)
    builder.cue("main", main_asset, loop=[0, 4800])
    builder.event("impact", ["main"])
    stem_asset = builder.asset("stem")
    builder.score("score", {"pad": stem_asset}, stinger="impact")
    builder.duck("A", "impact")
    builder.scene("replay", [("impact", main_asset)], score="score")
    export_path = Path(export_bank(builder.write(), root / "out", "game")["bank"])
    return export_path.parent, main_asset, stem_asset


def expect_path(root: Path, expected: str, use: str = "game") -> TideError:
    with pytest.raises(TideError) as err:
        verify_export(root / "bank.json", use)
    assert err.value.code == "CHECK_FAILED"
    assert expected in err.value.path
    return err.value


def rewrite_bank(root: Path, edit) -> dict:
    bank_path = root / "bank.json"
    bank = json.loads(bank_path.read_text())
    edit(bank)
    bank_path.write_text(json.dumps(bank, sort_keys=True))
    report_path = root / "rights.json"
    report = json.loads(report_path.read_text())
    report["bank_sha256"] = hashlib.sha256(bank_path.read_bytes()).hexdigest()
    report["included"] = sorted(bank["assets"])
    report_path.write_text(json.dumps(report, sort_keys=True))
    return bank


def write_trace(root: Path, edit) -> None:
    trace_path = root / "traces" / "replay.json"
    trace = json.loads(trace_path.read_text())
    edit(trace)
    trace_path.write_text(json.dumps(trace, sort_keys=True))
    trace_hash = hashlib.sha256(trace_path.read_bytes()).hexdigest()
    rewrite_bank(
        root, lambda bank: bank["scenes"]["replay"].update(trace_sha256=trace_hash)
    )


def test_missing_rights_report_has_file_path(tmp_path: Path):
    root, *_ = make_export(tmp_path)
    (root / "rights.json").unlink()
    expect_path(root, "rights.json")


def test_rights_included_must_equal_sorted_assets(tmp_path: Path):
    root, *_ = make_export(tmp_path)
    report_path = root / "rights.json"
    report = json.loads(report_path.read_text())
    report["included"] = []
    report_path.write_text(json.dumps(report))
    expect_path(root, "rights.json#/included")


@pytest.mark.parametrize(("field", "value"), [("version", 2), ("use", "pack")])
def test_rights_report_version_and_use_must_match(
    tmp_path: Path, field: str, value: object
):
    root, *_ = make_export(tmp_path)
    report_path = root / "rights.json"
    report = json.loads(report_path.read_text())
    report[field] = value
    report_path.write_text(json.dumps(report))
    expect_path(root, f"rights.json#/{field}")


def test_game_rights_report_must_have_no_incomplete_scenes(tmp_path: Path):
    root, *_ = make_export(tmp_path)
    report_path = root / "rights.json"
    report = json.loads(report_path.read_text())
    report["incomplete_scenes"] = ["replay"]
    report_path.write_text(json.dumps(report))
    expect_path(root, "rights.json#/incomplete_scenes")


def test_missing_expected_file_has_file_path(tmp_path: Path):
    root, *_ = make_export(tmp_path)
    (root / "provenance.json").unlink()
    expect_path(root, "provenance.json")


def test_wrong_audio_hash_points_at_asset(tmp_path: Path):
    root, asset, _ = make_export(tmp_path)
    audio = root / "audio" / f"{asset}.wav"
    content = bytearray(audio.read_bytes())
    content[-1] ^= 1
    audio.write_bytes(content)
    expect_path(root, f"#/assets/{asset}/sha256")


def test_asset_frame_count_must_match_decoded_frames(tmp_path: Path):
    root, asset, _ = make_export(tmp_path)
    rewrite_bank(root, lambda bank: bank["assets"][asset].update(frames=4799))
    expect_path(root, f"#/assets/{asset}/frames")


def test_pcm24_wav_is_rejected_even_when_hashes_match(tmp_path: Path):
    root, asset, _ = make_export(tmp_path)
    bank = json.loads((root / "bank.json").read_text())
    old_audio = root / "audio" / f"{asset}.wav"
    frames = bank["assets"][asset]["frames"]
    pcm = b"\0" * (frames * 2 * 3)
    wav = (
        b"RIFF"
        + struct.pack("<I", 36 + len(pcm))
        + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, 2, 48000, 48000 * 6, 6, 24)
        + b"data"
        + struct.pack("<I", len(pcm))
        + pcm
    )
    new_asset = hashlib.sha256(wav).hexdigest()
    record = bank["assets"].pop(asset)
    record.update(path=f"audio/{new_asset}.wav", sha256=new_asset)
    bank["assets"][new_asset] = record
    for cue in bank["cues"].values():
        if cue["asset_id"] == asset:
            cue["asset_id"] = new_asset
    old_audio.unlink()
    (root / "audio" / f"{new_asset}.wav").write_bytes(wav)
    write_trace(
        root,
        lambda trace: [
            play.update(asset_id=new_asset)
            for play in trace["plays"]
            if play.get("asset_id") == asset
        ],
    )
    rewrite_bank(
        root, lambda current: current.update(assets=bank["assets"], cues=bank["cues"])
    )
    error = expect_path(root, f"audio/{new_asset}.wav")
    assert "24-bit" in error.message or "24" in error.message


def test_loop_bounds_are_checked_against_asset_frames(tmp_path: Path):
    root, *_ = make_export(tmp_path)
    rewrite_bank(root, lambda bank: bank["cues"]["main"].update(loop=[20, 4801]))
    expect_path(root, "#/cues/main/loop")


@pytest.mark.parametrize("field", ["start_cue_id", "release_cue_id"])
def test_event_start_and_release_cues_must_resolve(tmp_path: Path, field: str):
    root, *_ = make_export(tmp_path)
    rewrite_bank(root, lambda bank: bank["events"]["impact"].update({field: "missing"}))
    expect_path(root, f"#/events/impact/{field}")


def test_event_take_cue_must_resolve(tmp_path: Path):
    root, *_ = make_export(tmp_path)
    rewrite_bank(
        root,
        lambda bank: bank["events"]["impact"]["takes"][0].update(cue_id="missing"),
    )
    expect_path(root, "#/events/impact/takes/0/cue_id")


def test_event_bus_must_resolve(tmp_path: Path):
    root, *_ = make_export(tmp_path)
    rewrite_bank(root, lambda bank: bank["events"]["impact"].update(bus="missing"))
    expect_path(root, "#/events/impact/bus")


def test_score_stem_asset_and_bus_must_resolve(tmp_path: Path):
    root, *_ = make_export(tmp_path)
    rewrite_bank(
        root,
        lambda bank: bank["scores"]["score"]["stems"]["pad"].update(asset_id="missing"),
    )
    expect_path(root, "#/scores/score/stems/pad/asset_id")
    root2, *_ = make_export(tmp_path / "second")
    rewrite_bank(
        root2,
        lambda bank: bank["scores"]["score"]["stems"]["pad"].update(bus="missing"),
    )
    expect_path(root2, "#/scores/score/stems/pad/bus")


def test_score_stinger_and_duck_events_must_resolve(tmp_path: Path):
    root, *_ = make_export(tmp_path)
    rewrite_bank(
        root,
        lambda bank: bank["scores"]["score"]["transitions"][0].update(
            stinger_event_id="missing"
        ),
    )
    expect_path(root, "#/scores/score/transitions/0/stinger_event_id")
    root2, *_ = make_export(tmp_path / "second")
    rewrite_bank(
        root2, lambda bank: bank["mix"]["profiles"]["A"][0].update(trigger="missing")
    )
    expect_path(root2, "#/mix/profiles/A/0/trigger")


def test_scene_trace_hash_must_match_bytes(tmp_path: Path):
    root, *_ = make_export(tmp_path)
    write_trace(root, lambda trace: trace.update(seed=2))
    # Keep the bank hash current but deliberately restore the stale scene trace hash.
    bank_path = root / "bank.json"
    bank = json.loads(bank_path.read_text())
    bank["scenes"]["replay"]["trace_sha256"] = "0" * 64
    bank_path.write_text(json.dumps(bank, sort_keys=True))
    report_path = root / "rights.json"
    report = json.loads(report_path.read_text())
    report["bank_sha256"] = hashlib.sha256(bank_path.read_bytes()).hexdigest()
    report_path.write_text(json.dumps(report, sort_keys=True))
    expect_path(root, "#/scenes/replay/trace_sha256")


def test_trace_play_asset_must_resolve(tmp_path: Path):
    root, *_ = make_export(tmp_path)
    write_trace(root, lambda trace: trace["plays"][0].update(asset_id="missing"))
    expect_path(root, "#/plays/0/asset_id")


def test_trace_play_take_must_resolve(tmp_path: Path):
    root, *_ = make_export(tmp_path)
    write_trace(root, lambda trace: trace["plays"][0].update(take_id="missing"))
    expect_path(root, "#/plays/0/take_id")


def test_trace_decision_event_must_resolve(tmp_path: Path):
    root, *_ = make_export(tmp_path)
    write_trace(
        root,
        lambda trace: trace["decisions"].append(
            {"kind": "stinger", "stinger_event_id": "missing"}
        ),
    )
    expect_path(root, "#/decisions/0/stinger_event_id")


def test_trace_music_score_must_resolve(tmp_path: Path):
    root, *_ = make_export(tmp_path)
    write_trace(
        root,
        lambda trace: trace["music"].update(score_id="missing"),
    )
    expect_path(root, "#/music/score_id")


def test_trace_action_event_must_resolve(tmp_path: Path):
    root, *_ = make_export(tmp_path)
    write_trace(
        root,
        lambda trace: trace["actions"].append({"op": "stop", "event_id": "missing"}),
    )
    expect_path(root, "#/actions/0/event_id")


def test_orphan_asset_is_rejected(tmp_path: Path):
    root, asset, _ = make_export(tmp_path)
    bank = json.loads((root / "bank.json").read_text())
    old_wav = (root / "audio" / f"{asset}.wav").read_bytes()
    altered = bytearray(old_wav)
    altered[44] ^= 1
    new_asset = hashlib.sha256(altered).hexdigest()
    orphan = copy.deepcopy(bank["assets"][asset])
    orphan.update(path=f"audio/{new_asset}.wav", sha256=new_asset)
    bank["assets"][new_asset] = orphan
    (root / "audio" / f"{new_asset}.wav").write_bytes(altered)
    rewrite_bank(root, lambda current: current.update(assets=bank["assets"]))
    expect_path(root, f"#/assets/{new_asset}")


def test_orphan_source_is_rejected(tmp_path: Path):
    root, asset, _ = make_export(tmp_path)
    bank = json.loads((root / "bank.json").read_text())
    source_id = "a" * 64
    bank["sources"][source_id] = {
        "source_id": source_id,
        "parents": [],
        "provenance": copy.deepcopy(bank["assets"][asset]["lineage"][0]),
    }
    rewrite_bank(root, lambda current: current.update(sources=bank["sources"]))
    expect_path(root, f"#/sources/{source_id}")


def test_source_parent_graph_must_be_closed(tmp_path: Path):
    root, asset, _ = make_export(tmp_path)
    bank = json.loads((root / "bank.json").read_text())
    source_id = "a" * 64
    bank["sources"][source_id] = {
        "source_id": source_id,
        "parents": ["missing"],
        "provenance": copy.deepcopy(bank["assets"][asset]["lineage"][0]),
    }
    bank["assets"][asset]["source_ids"] = [source_id]
    rewrite_bank(
        root,
        lambda current: current.update(sources=bank["sources"], assets=bank["assets"]),
    )
    expect_path(root, f"#/sources/{source_id}/parents/0")


def test_asset_rights_are_recomputed_for_export_use(tmp_path: Path):
    root, asset, _ = make_export(tmp_path)

    def deny(bank: dict) -> None:
        bank["assets"][asset]["lineage"][0]["rights"]["game"] = "deny"

    rewrite_bank(root, deny)
    error = expect_path(root, f"#/assets/{asset}")
    assert "RIGHTS_DENY" in error.message


def test_single_full_scale_pcm16_sample_is_allowed(tmp_path: Path):
    samples = [0] * 4800
    samples[37] = 32767
    root, *_ = make_export(tmp_path, samples)
    assert verify_export(root / "bank.json", "game")["valid"]


def test_four_consecutive_full_scale_pcm16_samples_fail(tmp_path: Path):
    samples = [0] * 4800
    samples[37:41] = [-32768] * 4
    root, asset, _ = make_export(tmp_path, samples)
    error = expect_path(root, f"audio/{asset}.wav")
    assert "full-scale" in error.message
