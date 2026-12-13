"""Tests for project operation handlers and authored event inspection."""

from __future__ import annotations

import json
from pathlib import Path

import tide.ops


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _palette() -> dict:
    return {
        "version": 1,
        "kind": "palette",
        "id": "test_palette",
        "mood": "quiet",
        "instruments": ["bell"],
        "motifs": [],
        "materials": [],
        "spaces": [],
        "priorities": [],
        "references": [],
        "avoid": [],
    }


def _event(event_id: str, cue_id: str) -> dict:
    return {
        "version": 1,
        "kind": "event",
        "id": event_id,
        "family": "foley",
        "behavior": "one_shot",
        "bus": "foley",
        "gain_db": 0,
        "priority": 1,
        "spatial": False,
        "polyphony": 1,
        "cooldown_frames": 0,
        "release_frames": 0,
        "selection": "first",
        "parameters": {},
        "takes": [{"id": "default", "cue_id": cue_id}],
    }


def test_inspect_reports_requested_and_missing_events(tmp_path: Path) -> None:
    _write_json(tmp_path / "palette.json", _palette())
    _write_json(tmp_path / "events" / "step.json", _event("step", "step_cue"))
    _write_json(tmp_path / "events" / "impact.json", _event("impact", "impact_cue"))

    envelope = tide.ops.invoke(
        "inspect", {"project": str(tmp_path), "events": ["step", "missing"]}
    )

    assert envelope["ok"] is True
    result = envelope["result"]
    assert result["project_id"] == "test_palette"
    assert result["events"] == {"present": ["step"], "missing": ["missing"]}
    assert result["summary"] == {"required": 2, "present": 1, "missing": 1}
    assert result["mappings"] == [
        {
            "event_id": "step",
            "family": "foley",
            "behavior": "one_shot",
            "bus": "foley",
            "cues": ["step_cue"],
            "cues_missing": ["step_cue"],
            "takes": 1,
        }
    ]
    assert result["buses"] == ["foley"]
    assert result["unmapped_cues"] == []


def test_inspect_lists_all_authored_events_when_events_omitted(tmp_path: Path) -> None:
    _write_json(tmp_path / "palette.json", _palette())
    _write_json(tmp_path / "events" / "step.json", _event("step", "step_cue"))
    _write_json(tmp_path / "events" / "impact.json", _event("impact", "impact_cue"))

    envelope = tide.ops.invoke("inspect", {"project": str(tmp_path)})

    assert envelope["ok"] is True
    assert envelope["result"]["events"] == {
        "present": ["impact", "step"],
        "missing": [],
    }
    assert envelope["result"]["summary"] == {"required": 2, "present": 2, "missing": 0}


def test_project_handlers_call_core_library(
    fake_libs, project: Path, tmp_path: Path
) -> None:
    validate = tide.ops.invoke("validate", {"project": str(project)})
    build = tide.ops.invoke(
        "build",
        {
            "project": str(project),
            "out": str(tmp_path / "out"),
            "target": "cue:bell",
        },
    )
    revision = tide.ops.invoke(
        "revision",
        {
            "project": str(project),
            "out": str(tmp_path / "out"),
            "name": "r1",
            "action": "diff",
        },
    )

    assert validate["result"] == {"valid": True, "documents": 3}
    assert build["result"]["target"] == "cue:bell"
    assert Path(build["result"]["bank"]).is_absolute()
    assert revision["result"]["name"] == "r1"
    assert revision["result"]["affected_events"] == []


def test_inspect_missing_palette_has_source_path(tmp_path: Path) -> None:
    envelope = tide.ops.invoke("inspect", {"project": str(tmp_path)})

    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "MISSING_SOURCE"
    assert envelope["error"]["path"] == str(tmp_path / "palette.json")
