"""Check the checked-in permission examples against release projection behavior."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from bankfx import tree_files

from tide.common import TideError
from tide.release import export_bank, verify_export

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CASES_ROOT = PROJECT_ROOT / "examples" / "rights"
CASE_NAMES = tuple(sorted(path.name for path in CASES_ROOT.iterdir() if path.is_dir()))
USES = ("game", "pack")


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _tree_bytes(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


def _assert_export_matches_expected(
    case_root: Path, output_root: Path, use: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    expected = _read(case_root / "expected.json")
    expectation = expected[use]
    names_by_hash = {asset_id: name for name, asset_id in expected["names"].items()}
    source_bank = _read(case_root / "bank.json")

    result = export_bank(case_root / "bank.json", output_root, use)
    export_root = Path(result["bank"]).parent
    exported_bank = _read(export_root / "bank.json")
    report = _read(export_root / "rights.json")

    assert result["included"] == len(expectation["assets"])
    assert result["excluded"] == len(expectation["excluded"])
    assert (
        sorted(names_by_hash[asset_id] for asset_id in exported_bank["assets"])
        == (expectation["assets"])
    )
    assert sorted(exported_bank["events"]) == expectation["events"]
    assert sorted(exported_bank["scenes"]) == expectation["scenes"]
    assert sorted(exported_bank["scores"]) == expectation["scores"]
    assert {
        names_by_hash[row["asset_id"]]: row["reason"].split(":", 1)[0]
        for row in report["excluded"]
    } == expectation["excluded"]
    assert report["incomplete_scenes"] == expectation["incomplete_scenes"]

    for scene_id, scene in exported_bank["scenes"].items():
        source_trace = case_root / source_bank["scenes"][scene_id]["trace"]
        exported_trace = export_root / scene["trace"]
        assert exported_trace.read_bytes() == source_trace.read_bytes()

    return expectation, result


@pytest.mark.parametrize("case_name", CASE_NAMES)
@pytest.mark.parametrize("use", USES)
def test_export_matches_expected_and_is_deterministic(
    tmp_path: Path, case_name: str, use: str
) -> None:
    case_root = CASES_ROOT / case_name
    output_root = tmp_path / "out"
    _expectation, result = _assert_export_matches_expected(case_root, output_root, use)
    export_root = Path(result["bank"]).parent
    first_tree = _tree_bytes(export_root)
    second_result = export_bank(case_root / "bank.json", output_root, use)
    second_tree = _tree_bytes(Path(second_result["bank"]).parent)
    assert second_tree == first_tree


@pytest.mark.parametrize("case_name", CASE_NAMES)
@pytest.mark.parametrize("use", USES)
def test_verify_export_matches_documented_outcome(
    tmp_path: Path, case_name: str, use: str
) -> None:
    case_root = CASES_ROOT / case_name
    expectation, result = _assert_export_matches_expected(
        case_root, tmp_path / "out", use
    )

    if use == "game" and expectation["incomplete_scenes"]:
        with pytest.raises(TideError) as error:
            verify_export(Path(result["bank"]), use)
        assert error.value.code == "CHECK_FAILED"
        assert any(
            scene_id in error.value.message
            for scene_id in expectation["incomplete_scenes"]
        )
    else:
        assert verify_export(Path(result["bank"]), use) == {
            "valid": True,
            "assets": len(expectation["assets"]),
            "use": use,
        }


def test_live_only_exclusion_keeps_trace_but_marks_scene_incomplete(
    tmp_path: Path,
) -> None:
    case_root = CASES_ROOT / "unrelated_roots"
    output_root = tmp_path / "out"
    result = export_bank(case_root / "bank.json", output_root, "game")
    source_bank = _read(case_root / "bank.json")
    exported_bank = _read(Path(result["bank"]))
    report = _read(Path(result["report"]))

    dropped_events = set(source_bank["events"]) - set(exported_bank["events"])
    assert dropped_events
    assert set(exported_bank["scenes"]) == set(source_bank["scenes"])
    for scene_id, source_scene in source_bank["scenes"].items():
        source_trace = _read(case_root / source_scene["trace"])
        referenced_events = {
            row["event_id"]
            for row in source_trace.get("plays", [])
            if "event_id" in row
        }
        referenced_events.update(
            row["event_id"]
            for row in source_trace.get("actions", [])
            if row.get("op") == "play" and "event_id" in row
        )
        referenced_events.update(
            row["stinger_event_id"]
            for row in source_trace.get("decisions", [])
            if row.get("stinger_event_id")
        )
        assert dropped_events.isdisjoint(referenced_events)
        exported_trace = (
            Path(result["bank"]).parent / exported_bank["scenes"][scene_id]["trace"]
        )
        assert (
            exported_trace.read_bytes()
            == (case_root / source_scene["trace"]).read_bytes()
        )

    assert report["incomplete_scenes"] == sorted(source_bank["scenes"])


def test_checked_in_cases_fit_the_fixture_size_limit() -> None:
    total_size = sum(
        path.stat().st_size for path in CASES_ROOT.rglob("*") if path.is_file()
    )
    assert total_size < 1_000_000


def test_generator_reproduces_checked_in_files(tmp_path: Path) -> None:
    generated_root = tmp_path / "rights"
    subprocess.run(
        [
            sys.executable,
            str(PROJECT_ROOT / "scripts" / "make_rights_cases.py"),
            "--output",
            str(generated_root),
        ],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )

    assert tree_files(generated_root) == tree_files(CASES_ROOT)
    assert _tree_bytes(generated_root) == _tree_bytes(CASES_ROOT)
