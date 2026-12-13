"""Reachable documents and native sources of each target kind."""

import json
from pathlib import Path

import pytest

from tests.core.fixtures import add_score, make_project
from tide.common import TideError
from tide.core.deps import closure, parse_target
from tide.core.project import load_project


def test_graph(tmp_path: Path) -> None:
    root = make_project(
        tmp_path,
        scene={"music": {"score_id": "song", "section": "intro", "level": 0}},
        event={"start_cue_id": "intro", "release_cue_id": "tail"},
    )
    add_score(root)
    event = json.loads((root / "events/footstep.json").read_text())
    (root / "events/gull.json").write_text(json.dumps(dict(event, id="gull")))
    for name in ("intro", "tail"):
        cue = json.loads((root / "cues/tone.json").read_text())
        (root / f"cues/{name}.json").write_text(json.dumps(dict(cue, id=name)))
    for source in (root, load_project(root)):
        assert closure(source, "cue:tone").events == []
        step = closure(source, "event:footstep")
        assert step.events == ["footstep"] and step.cues == ["intro", "tail", "tone"]
        score = closure(source, "score:song")
        assert (
            score.events == step.events
            and score.cues == step.cues
            and score.sources == ["a" * 64, "b" * 64]
        )
        scene = closure(source, "scene:replay")
        assert (
            scene.scenes == ["replay"]
            and scene.scores == ["song"]
            and scene.events == ["footstep", "gull"]
        )


@pytest.mark.parametrize(
    "target", ["cue:../tone", "mix:mix", "event:", "event", "scene:x:y"]
)
def test_bad_target(target: str) -> None:
    with pytest.raises(TideError, match="INVALID_INPUT"):
        parse_target(target)
