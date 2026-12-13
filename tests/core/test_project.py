"""Project loading, indexing and schema diagnostics."""

from pathlib import Path

import pytest

from tests.core.fixtures import make_project
from tide.common import TideError
from tide.core.project import load_project


def test_lookup(tmp_path: Path) -> None:
    project = load_project(make_project(tmp_path))
    assert project.doc("palette", "tiny")["kind"] == "palette"
    assert project.doc("mix", "mix")["max_voices"] > 0
    assert project.files["cue", "tone"] == "cues/tone.json"
    with pytest.raises(TideError, match="BAD_REFERENCE"):
        project.doc("event", "footstepp")


@pytest.mark.parametrize(
    ("changes", "code", "field"),
    [
        ({"id": "other"}, "INVALID_DOCUMENT", "id"),
        ({"kind": "other"}, "INVALID_DOCUMENT", "kind"),
        ({"version": 2}, "UNSUPPORTED_VERSION", "version"),
        ({"frames": 0}, "INVALID_DOCUMENT", "frames"),
    ],
)
def test_invalid(tmp_path: Path, changes: dict, code: str, field: str) -> None:
    with pytest.raises(TideError) as exc:
        load_project(make_project(tmp_path, cue=changes))
    assert exc.value.code == code and exc.value.hint
    assert exc.value.path == f"cues/tone.json#/{field}"


def test_duplicate_bus(tmp_path: Path) -> None:
    path = make_project(tmp_path) / "mix.json"
    path.write_text(path.read_text().replace('"buses": {', '"buses": {"music": {},'))
    with pytest.raises(TideError) as exc:
        load_project(tmp_path)
    assert exc.value.path == "mix.json#/buses/music"
    assert exc.value.code == "INVALID_DOCUMENT" and exc.value.hint
