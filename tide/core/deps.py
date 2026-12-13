"""Discover target dependencies without opening unrelated project documents."""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from tide.common import TideError
from tide.core.ports import Doc
from tide.core.project import COLLECTIONS, ID, Key, Project, filename, read_document
from tide.schemas.documents import validate_document


def parse_target(target: str) -> Key:
    kind, _, name = target.partition(":")
    if kind not in COLLECTIONS or not ID.fullmatch(name):
        raise TideError(
            "INVALID_INPUT",
            "target",
            f"Invalid target {target!r}",
            "Use cue:, event:, score: or scene: followed by a lowercase ID.",
        )
    return kind, name


@dataclass(frozen=True)
class Closure:
    target: str
    cues: list[str]
    events: list[str]
    scores: list[str]
    scenes: list[str]
    sources: list[str]

    def keys(self) -> set[Key]:
        return {
            (kind, name) for kind in COLLECTIONS for name in getattr(self, kind + "s")
        }


def score_sources(score: Doc) -> Iterator[tuple[str, str]]:
    for key, instrument in score["instruments"].items():
        if "source_id" in instrument:
            yield f"/instruments/{key}/source_id", instrument["source_id"]
    for key, stem in score["stems"].items():
        for index, part in enumerate(stem["performances"]):
            yield f"/stems/{key}/performances/{index}/source_id", part["source_id"]


def event_cues(event: Doc) -> Iterator[tuple[str, str]]:
    for i, take in enumerate(event["takes"]):
        yield f"/takes/{i}/cue_id", take["cue_id"]
    for key in ("start_cue_id", "release_cue_id"):
        if key in event:
            yield "/" + key, event[key]


def closure(project: Path | Project, target: str) -> Closure:
    """Scenes ship all live events. Other targets follow only explicit references."""
    kind, name = parse_target(target)
    ids: dict[str, set[str]] = {key: set() for key in COLLECTIONS}
    ids[kind].add(name)
    sources: set[str] = set()

    def fetch(kind: str, name: str) -> Doc:
        if isinstance(project, Project):
            return project.doc(kind, name)
        file = filename(kind, name)
        doc = read_document(project, file, kind)
        validate_document(doc, file)
        return doc

    def dependencies(group: str) -> Iterator[Doc]:
        # Leave missing edges for semantic validation at each referring field.
        # The requested target itself must always exist.
        for key in sorted(ids[group]):
            try:
                doc = fetch(group, key)
            except TideError as exc:
                if exc.code != "BAD_REFERENCE" or group == kind:
                    raise
                ids[group].remove(key)
                continue
            yield doc

    if kind == "scene":
        scene = fetch(kind, name)
        if isinstance(project, Project):
            ids["event"].update(project.docs.get("event", {}))
        else:
            ids["event"].update(p.stem for p in (project / "events").glob("*.json"))
        if "music" in scene:
            ids["score"].add(scene["music"]["score_id"])
    for score in dependencies("score"):
        ids["event"].update(
            t["stinger_event_id"]
            for t in score["transitions"]
            if "stinger_event_id" in t
        )
        sources.update(source for _, source in score_sources(score))
    for event in dependencies("event"):
        ids["cue"].update(cue for _, cue in event_cues(event))
    for cue in dependencies("cue"):
        sources.update(
            layer["source_id"] for layer in cue["layers"] if layer["type"] == "source"
        )
    return Closure(
        target,
        sorted(ids["cue"]),
        sorted(ids["event"]),
        sorted(ids["score"]),
        sorted(ids["scene"]),
        sorted(sources),
    )
