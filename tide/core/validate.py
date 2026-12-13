"""Validate references, signal bounds, selector coverage and scene timelines."""

from collections import defaultdict
from pathlib import Path
from typing import Any

from tide.common import SAMPLE_RATE, TideError
from tide.core.deps import closure, event_cues, score_sources
from tide.core.ports import Doc, Ports, default_ports
from tide.core.project import Project, collect_project, suggestion


class ValidationFailed(TideError):
    """All problems found during one validation pass."""

    def __init__(self, errors: list[TideError]) -> None:
        self.errors = errors
        first = errors[0]
        super().__init__(
            first.code,
            first.path,
            f"{len(errors)} problems; first: {first.message}",
            first.hint,
        )


def _valid(spec: Doc, value: Any) -> bool:
    if spec["type"] == "number":
        return type(value) in (int, float) and spec["min"] <= value <= spec["max"]
    if spec["type"] == "boolean":
        return isinstance(value, bool)
    return value in spec["values"]


def _uncovered(specs: Doc, conditions: list[Doc]) -> Doc | None:
    """Find a witness without enumerating dimensions covered by wildcards."""
    if not conditions:
        return {}
    if any(not condition for condition in conditions):
        return None
    key = next(iter(conditions[0]))
    for value in specs[key].get("values", [False, True]):
        matches = [
            {k: v for k, v in rule.items() if k != key}
            for rule in conditions
            if key not in rule or rule[key] == value
        ]
        gap = _uncovered(specs, matches)
        if gap is not None:
            return {key: value, **gap}
    return None


class _Checks:
    def __init__(self, project: Project, ports: Ports) -> None:
        self.project = project
        self.ports = ports
        self.errors: list[TideError] = []
        self.mix = project.doc("mix", "mix")
        self.buses = self.mix["buses"]
        self.events = project.docs.get("event", {})
        self.file = ""

    def error(
        self, path: str, message: str, hint: str, code: str = "INVALID_DOCUMENT"
    ) -> None:
        self.errors.append(TideError(code, self.file + "#" + path, message, hint))

    def reference(
        self, path: str, name: str, group: Doc, code: str = "BAD_REFERENCE"
    ) -> bool:
        if name in group:
            return True
        self.error(path, f"Unknown ID {name!r}", suggestion(name, list(group)), code)
        return False

    def record(self, path: str, source: str) -> Doc | None:
        try:
            return self.ports.sources.record(source)
        except TideError as exc:
            self.error(
                path,
                f"Source {source}: {exc.message}",
                exc.hint or "Import the source master.",
                exc.code,
            )
            return None

    def cue(self, doc: Doc) -> None:
        if "loop" in doc:
            start, end = doc["loop"]
            if not 0 <= start < end <= doc["frames"]:
                self.error(
                    "/loop",
                    f"Invalid loop {doc['loop']}",
                    f"Use 0 <= start < end <= {doc['frames']}.",
                    "BAD_LOOP",
                )
        for i, layer in enumerate(doc["layers"]):
            path = f"/layers/{i}"
            end = layer["offset_frame"] + layer["frames"]
            if end > doc["frames"]:
                self.error(
                    path + "/offset_frame",
                    f"Layer ends at {end}",
                    f"Move or shorten it to end by {doc['frames']}.",
                )
            envelope = layer["attack_frames"] + layer["release_frames"]
            if envelope > layer["frames"]:
                self.error(
                    path + "/attack_frames",
                    f"Envelope spans {envelope} frames",
                    f"Reduce attack plus release to at most {layer['frames']}.",
                )
            if layer["type"] == "osc":
                for key in ("hz", "end_hz"):
                    if key in layer:
                        hz = layer[key] * 2 ** (layer.get("pitch_st", 0) / 12)
                        if hz >= SAMPLE_RATE / 2:
                            self.error(
                                path + "/" + key,
                                f"Pitched frequency is {hz:g} Hz",
                                f"Reduce frequency or pitch below {SAMPLE_RATE // 2} Hz.",
                            )
            elif layer["type"] == "source":
                rec = self.record(path + "/source_id", layer["source_id"])
                start, end = layer["start_native"], layer["end_native"]
                if rec and not 0 <= start < end <= rec["frames"]:
                    self.error(
                        path + "/end_native",
                        f"Invalid native interval [{start},{end})",
                        f"Use 0 <= start < end <= {rec['frames']}.",
                        "BAD_REFERENCE",
                    )

    def routes(self, targeted: bool) -> None:
        if "master" not in self.buses:
            self.error(
                "/buses",
                "Missing master",
                "Define master with a null parent.",
                "BAD_ROUTE",
            )
        visited: set[str] = set()
        for key in self.buses:
            branch: set[str] = set()
            node = key
            while node not in visited:
                branch.add(node)
                parent = self.buses[node]["parent"]
                path = f"/buses/{node}/parent"
                if node == "master":
                    if parent is not None:
                        self.error(
                            path,
                            f"Master routes to {parent!r}",
                            "Set the master parent to null.",
                            "BAD_ROUTE",
                        )
                    break
                if parent is None or parent in branch:
                    self.error(
                        path,
                        f"Invalid or cyclic parent {parent!r}",
                        "Route this bus to master.",
                        "BAD_ROUTE",
                    )
                    break
                if not self.reference(path, parent, self.buses, "BAD_ROUTE"):
                    break
                node = parent
            visited.update(branch)
        for profile, ducks in self.mix["profiles"].items():
            for index, duck in enumerate(ducks):
                if targeted and duck["trigger"] not in self.events:
                    continue
                path = f"/profiles/{profile}/{index}"
                self.reference(path + "/trigger", duck["trigger"], self.events)
                self.reference(path + "/bus", duck["bus"], self.buses, "BAD_ROUTE")
        spatial = self.mix.get("spatial")
        if spatial and spatial["max_m"] <= spatial["reference_m"]:
            self.error(
                "/spatial/max_m",
                f"Maximum distance {spatial['max_m']} is too small",
                "Set max_m above reference_m.",
            )
        if self.mix["max_voices"] < 1:
            self.error("/max_voices", "Empty voice budget", "Allow at least one voice.")

    def params(self, path: str, specs: Doc, values: Doc) -> None:
        for key, value in values.items():
            if self.reference(
                path + "/" + key, key, specs, "INVALID_INPUT"
            ) and not _valid(specs[key], value):
                self.error(
                    path + "/" + key,
                    f"Invalid {key} value {value!r}",
                    f"Supply a value matching {specs[key]}.",
                    "INVALID_INPUT",
                )

    def event(self, doc: Doc) -> None:
        self.reference("/bus", doc["bus"], self.buses, "BAD_ROUTE")
        if doc["spatial"] and "spatial" not in self.mix:
            self.error(
                "/spatial",
                "Spatial event without distance settings",
                "Define spatial in mix.json.",
                "BAD_ROUTE",
            )
        cues = self.project.docs.get("cue", {})
        for path, key in event_cues(doc):
            if (
                self.reference(path, key, cues)
                and path.startswith("/takes/")
                and doc["behavior"] != "one_shot"
                and "loop" not in cues[key]
            ):
                self.error(
                    path,
                    f"{key!r} has no loop",
                    "Add a loop to the body cue or use one_shot.",
                    "BAD_LOOP",
                )
        specs = doc["parameters"]
        for key, spec in specs.items():
            if not _valid(spec, spec["default"]):
                self.error(
                    f"/parameters/{key}/default",
                    f"Invalid default {spec['default']!r}",
                    f"Choose a default within {spec}.",
                )
        ids = set()
        conditions = []
        for i, take in enumerate(doc["takes"]):
            if take["id"] in ids:
                self.error(
                    f"/takes/{i}/id",
                    f"Duplicate take {take['id']!r}",
                    "Give each take a distinct ID.",
                )
            ids.add(take["id"])
            when = take.get("when", {})
            self.params(f"/takes/{i}/when", specs, when)
            conditions.append(
                {
                    k: v
                    for k, v in when.items()
                    if k in specs and specs[k]["type"] != "number"
                }
            )
        gap = _uncovered(specs, conditions)
        if gap is not None:
            self.error(
                "/takes",
                f"No take covers {gap}",
                "Add a matching or unconditional take.",
            )
        self.offsets(doc)

    def offsets(self, doc: Doc) -> None:
        # Rules driven by the same parameter reach their endpoints together.
        ranges: defaultdict[tuple[str, str], list[float]] = defaultdict(
            lambda: [0.0, 0.0]
        )
        for i, rule in enumerate(doc.get("modulation", [])):
            name = rule["parameter"]
            spec = doc["parameters"].get(name)
            if not spec or spec["type"] != "number" or spec["min"] >= spec["max"]:
                self.error(
                    f"/modulation/{i}/parameter",
                    f"Cannot modulate with {name!r}",
                    "Use a numeric parameter with min < max.",
                    "BAD_REFERENCE",
                )
                continue
            pair = ranges[rule["target"], name]
            for j, value in enumerate(rule["range"]):
                pair[j] += value
        for key, low, high in (("gain_db", -120, 24), ("pitch_st", -96, 96)):
            pairs = [v for (target, _), v in ranges.items() if target == key]
            lower = sum(map(min, pairs))
            upper = sum(map(max, pairs))
            for i, take in enumerate(doc["takes"]):
                base = doc.get(key, 0) + take.get(key, 0)
                if base + lower < low or base + upper > high:
                    self.error(
                        f"/takes/{i}",
                        f"Effective {key} spans {base + lower} to {base + upper}",
                        f"Keep combined event, take and modulation within [{low},{high}].",
                    )

    def score(self, doc: Doc) -> None:
        records = {}
        for path, source in score_sources(doc):
            if source not in records:
                rec = self.record(path, source)
                if rec is not None:
                    records[source] = rec
        for i, transition in enumerate(doc["transitions"]):
            if "stinger_event_id" in transition:
                self.reference(
                    f"/transitions/{i}/stinger_event_id",
                    transition["stinger_event_id"],
                    self.events,
                )
        try:
            self.ports.music.validate_score(
                doc,
                records=records,
                buses=sorted(self.buses),
                events=sorted(self.events),
            )
        except TideError as exc:
            self.error(
                exc.path.split("#")[-1] if "#" in exc.path else "",
                exc.message,
                exc.hint or "Correct the score.",
                exc.code,
            )

    def scene(self, doc: Doc) -> None:
        music = doc.get("music")
        sections = None
        scores = self.project.docs.get("score", {})
        if music and self.reference("/music/score_id", music["score_id"], scores):
            sections = {s["id"]: s for s in scores[music["score_id"]]["sections"]}
            self.reference("/music/section", music["section"], sections)
        for group in ("markers", "expected", "actions"):
            for i, item in enumerate(doc[group]):
                if item["frame"] >= doc["frames"]:
                    self.error(
                        f"/{group}/{i}/frame",
                        f"Frame {item['frame']} outside scene",
                        f"Use a frame below {doc['frames']}.",
                    )
        emitters = doc["emitters"].copy()
        played = set()
        for i, action in sorted(
            enumerate(doc["actions"]), key=lambda pair: pair[1]["frame"]
        ):
            path = f"/actions/{i}"
            op = action["op"]
            if op in ("level", "section"):
                if not music:
                    self.error(
                        path + "/op",
                        f"{op} without music",
                        "Set scene music first.",
                        "BAD_REFERENCE",
                    )
                elif op == "section" and sections is not None:
                    self.reference(path + "/section", action["section"], sections)
            if "emitter" not in action:
                continue
            emitter = action["emitter"]
            if op == "play" and "position" in action:
                emitters[emitter] = action["position"]
            self.reference(path + "/emitter", emitter, emitters)
            if op == "move":
                continue
            key = action["event_id"]
            if not self.reference(path + "/event_id", key, self.events):
                continue
            self.params(
                path + "/params",
                self.events[key]["parameters"],
                action.get("params", {}),
            )
            if op == "play":
                played.add((key, emitter))
            elif (key, emitter) not in played:
                self.error(
                    path + "/event_id",
                    f"No earlier play of {key} on {emitter}",
                    "Play the event on this emitter first.",
                    "BAD_REFERENCE",
                )


def validate_project(
    project: Project, ports: Ports, target: str | None = None
) -> list[TideError]:
    """Check a schema-valid project or its selected subgraph without modifying it."""
    if target is not None:
        try:
            keys = closure(project, target).keys()
        except TideError as exc:
            return [exc]
        project = Project(
            project.root,
            {
                kind: {
                    name: doc
                    for name, doc in group.items()
                    if kind in ("palette", "mix") or (kind, name) in keys
                }
                for kind, group in project.docs.items()
            },
            project.files,
        )
    if len(project.docs.get("palette", {})) != 1:
        return [
            TideError(
                "INVALID_DOCUMENT",
                "palette.json#",
                "Expected one palette",
                "Define exactly one palette.json.",
            )
        ]
    checks = _Checks(project, ports)
    checks.file = "mix.json"
    checks.routes(target is not None)
    for kind, check in (
        ("cue", checks.cue),
        ("event", checks.event),
        ("score", checks.score),
        ("scene", checks.scene),
    ):
        for name, doc in project.docs.get(kind, {}).items():
            checks.file = project.files[kind, name]
            check(doc)
    return checks.errors


def validate(
    project: Path, target: str | None = None, *, ports: Ports | None = None
) -> Doc:
    """Validate the project and return a compact document count."""
    try:
        only = closure(project, target).keys() if target is not None else None
    except TideError as exc:
        raise ValidationFailed([exc]) from exc
    loaded, errors = collect_project(project, only)
    if not errors:
        errors = validate_project(loaded, ports or default_ports(project), target)
    if errors:
        raise ValidationFailed(errors)
    return {"valid": True, "documents": len(loaded.files)}
