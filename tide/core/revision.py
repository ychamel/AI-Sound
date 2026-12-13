"""Compare working authoring inputs with immutable approvals and apply selected edits."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from tide.common import TideError, canonical_json, digest
from tide.core.build import build
from tide.core.deps import closure, event_cues, score_sources
from tide.core.pins import (
    PinView,
    _directory,
    _overlay,
    conflict,
    resolve_pin,
    save_pin,
)
from tide.core.ports import Doc, Ports, default_ports
from tide.core.project import Key, filename, load_project
from tide.core.stemkeys import stem_inputs


def _write(path: Path, doc: Doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(canonical_json(doc), encoding="utf-8")


def _rules(mix: Doc, bus: str) -> Doc:
    return {
        p: [r for r in rows if r["bus"] == bus] for p, rows in mix["profiles"].items()
    }


def _index(docs: Doc) -> dict[str, str]:
    """Use one canonical selector per difference. Profile rules belong to their bus."""
    values: Doc = {}
    slots: dict[str, list[str]] = {}
    for name, cue in docs["cue"].items():
        values[f"source:{name}"] = cue
        for i, layer in enumerate(cue["layers"]):
            if layer["type"] == "source":
                slots.setdefault(layer["source_id"], []).append(f"cue:{name}/{i}")
    for name, score in docs["score"].items():
        values[f"composition:{name}"] = score
        for pointer, source in score_sources(score):
            slots.setdefault(source, []).append(f"score:{name}{pointer}")
        for stem in score["stems"]:
            values[f"performance:{name}/{stem}"] = stem_inputs(score, stem)
    for source, paths in slots.items():
        values[f"source:{source}"] = sorted(paths)
    for name, event in docs["event"].items():
        actions = {}
        for scene_id, scene in docs["scene"].items():
            rows = [a for a in scene["actions"] if a.get("event_id") == name]
            if rows:
                actions[scene_id] = [scene["seed"], rows]
        values[f"performance:{name}"] = [event, actions]
    mix = docs["mix"]["mix"]
    values["mix:mix"] = [mix["max_voices"], mix["spatial"]]
    for bus, row in mix["buses"].items():
        values[f"mix:{bus}"] = [row, _rules(mix, bus)]
    return {item: digest(value) for item, value in values.items()}


def _select(items: list[str], docs: Doc, index: dict[str, str]) -> Doc:
    categories: Doc = {}
    for item in items:
        cat, _, key = item.partition(":")
        if cat == "performance" and item not in index:
            matches = [
                name for name, score in docs["score"].items() if key in score["stems"]
            ]
            if len(matches) == 1:
                key = f"{matches[0]}/{key}"
                item = f"{cat}:{key}"
        if (
            item.startswith("mix:profile:")
            and key[8:] in docs["mix"]["mix"]["profiles"]
        ):
            value = digest(docs["mix"]["mix"]["profiles"][key[8:]])
        elif item in index:
            value = index[item]
        else:
            raise conflict(
                item, "Unknown or ambiguous selector. Qualify stems with score/stem."
            )
        categories.setdefault(cat, {})[key] = {"hash": value}
    return categories


def _items(categories: Doc) -> list[str]:
    return sorted(
        f"{cat}:{key}" for cat, entries in categories.items() for key in entries
    )


def _affected(old: Doc, new: Doc, changes: set[str]) -> list[str]:
    affected = set()
    # A duck-only edit affects its triggers. Bus settings affect the entire subtree.
    for bus, row in old["mix"]["mix"]["buses"].items():
        if new["mix"]["mix"]["buses"].get(bus) == row:
            changes.discard(f"mix:{bus}")
    for docs in (old, new):
        mix = docs["mix"]["mix"]
        for name, event in docs["event"].items():
            deps = {f"performance:{name}", "mix:mix"}
            deps.update(f"source:{cue}" for _, cue in event_cues(event))
            bus = event["bus"]
            while bus and f"mix:{bus}" not in deps:
                deps.add(f"mix:{bus}")
                bus = mix["buses"].get(bus, {}).get("parent")
            if changes & deps:
                affected.add(name)
        for score_id, score in docs["score"].items():
            if f"composition:{score_id}" in changes or any(
                f"performance:{score_id}/{stem}" in changes for stem in score["stems"]
            ):
                affected.update(
                    t["stinger_event_id"]
                    for t in score["transitions"]
                    if "stinger_event_id" in t
                )
        other = new if docs is old else old
        for profile, rules in mix["profiles"].items():
            for rule in rules:
                if rule not in other["mix"]["mix"]["profiles"].get(profile, []):
                    affected.add(rule["trigger"])
    return sorted(affected)


def _snapshot(root: Path, out: Path, ports: Ports, items: list[str] | None) -> PinView:
    """Build each scene and any targets outside the previously covered closures."""
    project = load_project(root)
    docs = project.docs
    index = _index(docs)
    categories = _select(items or sorted(index), docs, index)
    covered: set[Key] = set()
    graph: Doc = {}
    traces: Doc = {}
    audio: dict[str, bytes] = {}
    refs: Doc = {"cue": {}, "stem": {}}
    sources: Doc = {}
    for kind in ("scene", "score", "event", "cue"):
        for name in sorted(docs[kind]):
            if (kind, name) in covered:
                continue
            target = f"{kind}:{name}"
            deps = closure(project, target)
            folder = out if not graph else out / "targets" / f"{kind}-{name}"
            result = build(root, folder, target, ports=ports)
            bank = json.loads(Path(result["bank"]).read_text(encoding="utf-8"))
            keys = deps.keys()
            graph[target] = sorted(
                [f"{k}:{v}" for k, v in keys] + [f"source:{s}" for s in deps.sources]
            )
            covered.update(keys)
            sources.update(bank["sources"])
            if "trace" in result:
                traces[name] = json.loads(
                    Path(result["trace"]).read_text(encoding="utf-8")
                )
            for key, row in bank["assets"].items():
                if key not in audio:
                    audio[key] = (folder / "bank" / row["path"]).read_bytes()
            for cue, row in bank["cues"].items():
                refs["cue"][cue] = row["asset_id"]
            for score, music in bank["scores"].items():
                for stem, row in music["stems"].items():
                    refs["stem"][f"{score}/{stem}"] = row["asset_id"]
    manifest = {
        "target": next(iter(graph), None),
        "targets": list(graph),
        "dependencies": graph,
        "categories": categories,
        "all": not items,
        "refs": refs,
        "sources": sources,
    }
    return PinView(manifest, docs, audio, traces)


def _documents(docs: Doc) -> dict[Key, Doc]:
    return {
        (kind, name): doc for kind, group in docs.items() for name, doc in group.items()
    }


def _stage(
    root: Path, stage: Path, base: Doc, incoming: Doc, selection: Doc
) -> dict[Path, Path]:
    """Apply the build overlay in isolation before replacing any working files."""
    view = PinView({"categories": selection}, incoming)
    originals = _documents(base)
    changed = {}
    staged: Doc = {kind: {} for kind in base}
    keys = set(originals)
    for kind, cat in (
        ("cue", "source"),
        ("event", "performance"),
        ("score", "composition"),
    ):
        keys.update(
            (kind, key) for key in selection.get(cat, {}) if key in incoming[kind]
        )
    for kind, key in sorted(keys):
        file = filename(kind, key)
        try:
            doc = _overlay(view, root, kind, key)
        except (KeyError, IndexError, TypeError) as exc:
            raise conflict(file, f"Incompatible dependency: {exc}") from exc
        staged[kind][key] = doc
        _write(stage / file, doc)
        if doc != originals.get((kind, key)):
            changed[root / file] = stage / file
    # A missing scene, changed scene seed or missing master slot can prevent
    # the overlay from reproducing a selected entry even when the file is valid.
    applied = _select(_items(selection), staged, _index(staged))
    for category, entries in selection.items():
        for key, entry in entries.items():
            if applied[category][key] != entry:
                raise conflict(
                    f"{category}:{key}",
                    "Cannot reproduce the selection with these dependencies",
                )
    return changed


def _plays(view: PinView, event: str) -> list[tuple[str, Doc]]:
    # A changed source can be played with the original event choices.
    return [
        (name, dict(row, asset_id=None))
        for name, trace in sorted(view.traces.items())
        for row in trace["plays"]
        if row["event_id"] == event
    ]


def _verify(view: PinView, staged: PinView, selection: Doc) -> None:
    saved = view.manifest["refs"]["stem"]
    rendered = staged.manifest["refs"]["stem"]
    for key in selection.get("performance", {}):
        if "/" in key:
            if saved[key] != rendered.get(key):
                raise conflict(key, "Rendered stem differs from the approved WAV")
        elif _plays(view, key) != _plays(staged, key):
            raise conflict(
                key, "Restore the original scene seed and voice decisions first"
            )


def _keep(
    project: Path, dest: Path, view: PinView, working: Doc, selection: Doc, ports: Ports
) -> Doc:
    name = view.manifest["name"]
    number = 2
    while _directory(project, f"{name}-{number}").exists():
        number += 1
    fork = f"{name}-{number}"
    pinned = _items(view.manifest["categories"])
    approved = None if view.manifest["all"] else sorted(set(pinned + _items(selection)))
    with TemporaryDirectory(dir=project / ".tide") as tmp:
        root = Path(tmp) / "base"
        stage = Path(tmp) / "project"
        for (kind, key), doc in _documents(view.docs).items():
            _write(root / filename(kind, key), doc)
        _stage(root, stage, view.docs, working, selection)
        result = _snapshot(stage, dest.parent / fork / "build", ports, approved)
        result.manifest["parent"] = name
        return {"manifest": str(save_pin(project, fork, result)), "revision": fork}


def _restore(
    project: Path, view: PinView, working: Doc, selection: Doc, ports: Ports
) -> None:
    with TemporaryDirectory(dir=project / ".tide") as tmp:
        stage = Path(tmp) / "project"
        files = _stage(project, stage, working, view.docs, selection)
        if selection.get("performance"):
            _verify(view, _snapshot(stage, Path(tmp) / "check", ports, None), selection)
        for path, source in files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            source.replace(path)


def revision(
    project: Path,
    out: Path,
    action: str,
    name: str,
    items: list[str] | None = None,
    *,
    ports: Ports | None = None,
) -> Doc:
    """Keep forks the named approval. Restore verifies dependencies before writing."""
    project, out = project.resolve(), out.resolve()
    ports = ports or default_ports(project)
    folder = _directory(project, name)
    dest = out / "revisions" / name
    manifest = folder / "manifest.json"
    summary: Doc = {"name": name, "manifest": str(manifest), "affected_events": []}
    if action == "pin":
        if folder.exists():
            raise conflict(name, "Pin already exists")
        view = _snapshot(project, dest / "build", ports, items)
        save_pin(project, name, view)
        summary["changes"] = {
            "added": [],
            "changed": [],
            "removed": [],
            "pinned": _items(view.manifest["categories"]),
        }
        return summary
    if action not in ("diff", "restore", "keep"):
        raise TideError(
            "INVALID_INPUT", "action", action, "Choose pin, diff, restore or keep."
        )
    view = resolve_pin(project, name)
    if action != "diff" and not items:
        raise conflict(name, "Select items explicitly for keep or restore")
    working = load_project(project).docs
    old, new = _index(view.docs), _index(working)
    pinned = _items(view.manifest["categories"])
    changed = {item for item in old.keys() & new.keys() if old[item] != new[item]}
    added, removed = new.keys() - old.keys(), old.keys() - new.keys()
    summary["changes"] = {
        "added": sorted(added),
        "changed": sorted(changed),
        "removed": sorted(removed),
        "pinned": pinned,
    }
    summary["affected_events"] = _affected(
        view.docs, working, changed | added | removed
    )
    if action == "diff":
        _write(dest / "diff.json", dict(summary, version=1))
        return summary

    keep = action == "keep"
    incoming = working if keep else view.docs
    selection = _select(items or [], incoming, new if keep else old)
    profiles = view.docs["mix"]["mix"]["profiles"]
    for item in _items(selection):
        if keep:
            if item.startswith("mix:profile:"):
                profile = item.split(":")[-1]
                if incoming["mix"]["mix"]["profiles"][profile] != profiles.get(profile):
                    continue
            if item not in changed | added:
                raise conflict(item, "Select a changed or added item to keep")
        elif not view.manifest["all"] and item not in pinned:
            raise conflict(item, "Only approved items may be restored")

    if keep:
        summary.update(_keep(project, dest, view, working, selection, ports))
    else:
        _restore(project, view, working, selection, ports)
    return summary
