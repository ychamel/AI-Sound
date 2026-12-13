"""Immutable, content-verified revision storage outside the render cache."""

import json
import re
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from tide.common import TideError, canonical_json, digest
from tide.core.deps import closure, score_sources
from tide.core.ports import Doc, Native, SourcePort
from tide.core.project import Project, filename, read_document
from tide.core.stemkeys import stem_inputs
from tide.schemas.documents import KINDS, validate_document


@dataclass(frozen=True)
class PinView:
    """Snapshot shared by revision and build.

    docs follows Project.docs, traces maps scene IDs to resolved traces and audio
    maps WAV SHA-256 to file bytes. manifest contains target(s), dependencies,
    categories[category][selector] = {"hash": ..., ...}, refs["cue"][cue_id]
    and refs["stem"]["score/stem"] = asset ID, and optionally sources (records).
    Only selectors in categories are approved. Other data supports diff/restore.
    """

    manifest: Doc
    docs: dict[str, dict[str, Doc]]
    audio: dict[str, bytes] = field(default_factory=dict)
    traces: dict[str, Doc] = field(default_factory=dict)


def conflict(path: str, message: str) -> TideError:
    return TideError(
        "PIN_CONFLICT",
        path,
        message,
        "Restore the intact snapshot and its dependencies or approve a new pin under a different name.",
    )


def _directory(project: Path, name: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name):
        raise conflict(
            name, "Invalid pin name. Use letters, digits, dots, underscores or hyphens."
        )
    return project / ".tide" / "pins" / name


def save_pin(project: Path, name: str, view: PinView) -> Path:
    """Publish a complete snapshot once and return its manifest path."""
    dest = _directory(project, name)
    if dest.exists():
        raise conflict(name, "Pin already exists")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=dest.parent) as staging:
            root = Path(staging)
            (root / "audio").mkdir()
            for key, data in view.audio.items():
                if sha256(data).hexdigest() != key:
                    raise conflict(key, "Incorrect WAV hash")
                (root / "audio" / f"{key}.wav").write_bytes(data)
            hashes: Doc = {"audio": sorted(view.audio)}
            for label, items in (("docs", view.docs), ("traces", view.traces)):
                hashes[label] = digest(items)
                (root / f"{label}.json").write_text(
                    canonical_json(items), encoding="utf-8"
                )
            manifest = dict(view.manifest, version=1, name=name, hashes=hashes)
            manifest.setdefault("refs", {})
            manifest.setdefault("categories", {})
            (root / "manifest.json").write_text(
                canonical_json(manifest), encoding="utf-8"
            )
            (root / "manifest.sha256").write_text(digest(manifest), encoding="ascii")
            root.rename(dest)
    except OSError as exc:
        raise conflict(name, str(exc)) from exc
    return dest / "manifest.json"


def load_pin(project: Path, name: str) -> Doc:
    """Read and verify just the manifest."""
    root = _directory(project, name)
    try:
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        if (
            not isinstance(manifest, dict)
            or manifest.get("version") != 1
            or manifest.get("name") != name
            or digest(manifest)
            != (root / "manifest.sha256").read_text(encoding="ascii")
        ):
            raise conflict(name, "Invalid or altered manifest")
        return manifest
    except (ValueError, OSError) as exc:
        raise conflict(name, f"Cannot read pin manifest: {exc}") from exc


def resolve_pin(project: Path, name: str) -> PinView:
    """Verify every saved input before it may replace a working input."""
    manifest = load_pin(project, name)
    root = _directory(project, name)
    try:
        hashes = manifest["hashes"]

        def read_group(label: str) -> Doc:
            group = json.loads((root / f"{label}.json").read_text(encoding="utf-8"))
            if not isinstance(group, dict) or digest(group) != hashes[label]:
                raise conflict(name, f"Invalid saved {label}")
            return group

        audio = {}
        for key in hashes["audio"]:
            if not re.fullmatch("[a-f0-9]{64}", key):
                raise conflict(name, "Invalid WAV reference")
            data = (root / "audio" / f"{key}.wav").read_bytes()
            if sha256(data).hexdigest() != key:
                raise conflict(key, "Saved WAV hash mismatch")
            audio[key] = data
        return PinView(manifest, read_group("docs"), audio, read_group("traces"))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise conflict(name, f"Cannot resolve pin: {exc}") from exc


@dataclass(frozen=True)
class PinnedSources:
    """Native masters stay content addressed in the store."""

    view: PinView
    working: SourcePort

    def record(self, source_id: str) -> Doc:
        records = self.view.manifest.get("sources", {})
        if source_id in records and selected(self.view, "source", source_id):
            return records[source_id]
        return self.working.record(source_id)

    def read_native(self, source_id: str) -> Native:
        return self.working.read_native(source_id)


def selected(view: PinView, category: str, key: str) -> bool:
    return view.manifest.get("all", False) or key in view.manifest["categories"].get(
        category, {}
    )


def saved_audio(view: PinView, stage: str, key: str) -> bytes | None:
    if stage == "cue":
        pinned = selected(view, "source", key)
    else:
        pinned = selected(view, "performance", key) or selected(
            view, "performance", key.split("/")[1]
        )
    if not pinned:
        return None
    try:
        return view.audio[view.manifest["refs"][stage][key]]
    except KeyError as exc:
        raise conflict(key, "Missing approved WAV reference") from exc


def _mix(view: PinView, current: Doc) -> Doc:
    saved = view.docs["mix"]["mix"]
    selectors = view.manifest["categories"].get("mix", {})
    if "mix" in selectors:
        return saved
    for key in selectors:
        if key.startswith("profile:"):
            profile = key.split(":")[1]
            current["profiles"][profile] = saved["profiles"][profile]
        else:
            current["buses"][key] = saved["buses"][key]
            for profile, rules in current["profiles"].items():
                current["profiles"][profile] = [r for r in rules if r["bus"] != key] + [
                    r for r in saved["profiles"][profile] if r["bus"] == key
                ]
    return current


def _masters(view: PinView, doc: Doc, saved: Doc) -> None:
    """Rebind only approved source slots, preserving editable processing."""
    if saved["kind"] == "score":
        slots = list(score_sources(saved))
    else:
        slots = [
            (f"/layers/{index}/source_id", layer["source_id"])
            for index, layer in enumerate(saved["layers"])
            if layer["type"] == "source"
        ]
    for pointer, source in slots:
        if not selected(view, "source", source):
            continue
        row = doc
        for part in pointer.strip("/").split("/")[:-1]:
            row = row[int(part)] if isinstance(row, list) else row[part]
        if "source_id" not in row:
            raise conflict(pointer, "Approved source slot no longer exists")
        row["source_id"] = source


def performance_events(view: PinView) -> set[str]:
    return set(view.manifest["categories"].get("performance", {})).intersection(
        view.docs.get("event", {})
    )


def _overlay(view: PinView, root: Path, kind: str, key: str) -> Doc:
    group = view.docs.get(kind, {})
    category = {"score": "composition", "cue": "source", "event": "performance"}.get(
        kind
    )
    if view.manifest.get("all") or (category and selected(view, category, key)):
        return group[key]
    doc = read_document(root, filename(kind, key), kind)
    if kind == "mix" and view.manifest["categories"].get("mix"):
        return _mix(view, doc)
    if kind in ("cue", "score") and key in group:
        _masters(view, doc, group[key])
    if kind == "score" and key in group:
        saved = group[key]
        for stem, row in saved["stems"].items():
            if selected(view, "performance", stem) or selected(
                view, "performance", f"{key}/{stem}"
            ):
                doc["stems"][stem] = row
                if stem_inputs(doc, stem) != stem_inputs(saved, stem):
                    raise conflict(
                        f"{key}/{stem}",
                        "Restore the matching composition before reusing this performance",
                    )
    if kind == "scene" and key in group:
        saved = group[key]
        events = performance_events(view)
        if events and doc["actions"] != saved["actions"]:
            doc["actions"] = [
                a for a in doc["actions"] if a.get("event_id") not in events
            ] + [a for a in saved["actions"] if a.get("event_id") in events]
            doc["actions"].sort(key=lambda a: a["frame"])
    return doc


@dataclass(frozen=True)
class _Overlay(Project):
    """Resolve pinned substitutions before walking edges, even for deleted files."""

    view: PinView

    def doc(self, kind: str, id: str) -> Doc:
        if (kind, id) in self.files:
            return super().doc(kind, id)
        file = filename(kind, id)
        doc = _overlay(self.view, self.root, kind, id)
        validate_document(doc, file)
        if kind != "palette" and doc.get("id", "mix") != id:
            raise conflict(file, "Mismatched document ID")
        name = doc.get("id", "mix")
        self.files[kind, name] = file
        self.docs[kind][name] = doc
        return doc


def pinned_project(root: Path, target: str, view: PinView) -> Project:
    """Load only reachable documents, using the same closure walker as build."""
    project = _Overlay(root, {kind: {} for kind in KINDS}, {}, view)
    try:
        if view.manifest.get("all"):
            project.doc("palette", next(iter(view.docs["palette"])))
        else:
            project.doc("palette", "palette")
        project.doc("mix", "mix")
        if target.startswith("scene:"):
            names = set(view.docs.get("event", {}))
            if not view.manifest.get("all"):
                names = {path.stem for path in (root / "events").glob("*.json")} | {
                    name for name in names if selected(view, "performance", name)
                }
            for name in sorted(names):
                project.doc("event", name)
        closure(project, target)
    except (KeyError, IndexError, StopIteration, TypeError) as exc:
        raise conflict(target, f"Missing pinned dependency: {exc}") from exc
    return Project(root, project.docs, project.files)


def pinned_plays(view: PinView, scene: str, trace: Doc, assets: Doc) -> Doc:
    """Preserve selected decisions without freezing unrelated scene requests."""
    events = performance_events(view)
    if not events or scene not in view.docs.get("scene", {}):
        return trace
    if scene not in view.traces:
        raise conflict(scene, "Missing approved event trace")
    saved = [row for row in view.traces[scene]["plays"] if row["event_id"] in events]
    plays = trace["plays"].copy()
    indices = [i for i, row in enumerate(plays) if row["event_id"] in events]
    if len(indices) != len(saved):
        raise conflict(scene, "Approved play count conflicts with this timeline")
    for index, row in zip(indices, saved, strict=True):
        current = plays[index]
        if any(
            row.get(k) != current.get(k)
            for k in ("frame", "event_id", "emitter", "status", "stolen", "interrupted")
        ):
            raise conflict(
                scene, "Approved performance conflicts with current voice decisions"
            )
        approved = row.copy()
        if row["status"] == "played":
            if row["cue_id"] not in assets:
                raise conflict(scene, "Approved take needs a missing cue")
            approved["asset_id"] = assets[row["cue_id"]]["asset_id"]
        plays[index] = approved
    return dict(trace, plays=plays)
