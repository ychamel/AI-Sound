"""Build a deterministic review bank from a validated target or approved pin."""

import json
from collections.abc import Callable
from functools import partial
from importlib import import_module
from pathlib import Path

import numpy as np

from tide.common import CHANNELS, TideError, canonical_json, digest
from tide.core.bank import add_asset, new_bank, source_records
from tide.core.cache import RENDERER_REV, Cache
from tide.core.deps import closure, event_cues
from tide.core.pins import (
    PinnedSources,
    PinView,
    conflict,
    performance_events,
    pinned_plays,
    pinned_project,
    resolve_pin,
    saved_audio,
)
from tide.core.ports import Doc, Native, Ports, default_ports
from tide.core.project import Project, load_project
from tide.core.stemkeys import render_key, stem_inputs, stem_sources
from tide.core.trace import compile_trace
from tide.core.validate import ValidationFailed, validate_project


def render_cue(cue: Doc, read_source: Callable[[str], Native]) -> np.ndarray:
    return import_module("tide.core.cue_render").render_cue(cue, read_source)


def _write(path: Path, doc: Doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(canonical_json(doc), encoding="utf-8")


def _affected(path: Path, target: str, keys: Doc, events: Doc) -> list[str]:
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
        if previous["target"] != target:
            return []
        old = previous["keys"]["cue"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return sorted(
        name
        for name, event in events.items()
        if any(old.get(cue) != keys[cue] for _, cue in event_cues(event))
    )


def _audio(
    project: Project,
    root: Path,
    bank: Doc,
    keys: Doc,
    cache: Cache,
    ports: Ports,
    view: PinView | None,
) -> None:
    def asset(
        stage: str,
        name: str,
        doc: Doc,
        inputs: Doc,
        ids: list[str],
        frames: int,
        render: Callable[[], np.ndarray],
    ) -> str:
        key = keys[stage][name] = render_key(stage, inputs, ids, bank["sources"])
        origin = f"{stage}:{name}"
        saved = saved_audio(view, stage, name) if view else None
        if saved is not None:
            return add_asset(root, bank, origin, doc, ids, frames, saved)
        audio = cache.get_audio(key, stage, frames)
        if audio is None:
            audio = np.asarray(render(), dtype=np.float32)
            if audio.shape != (frames, CHANNELS) or not np.isfinite(audio).all():
                raise TideError(
                    "INVALID_INPUT",
                    origin,
                    "Invalid dry render",
                    f"Supply {frames} finite stereo frames.",
                )
            cache.put_audio(key, audio, stage)
        return add_asset(root, bank, origin, doc, ids, frames, audio)

    for name, cue in sorted(project.docs["cue"].items()):
        ids = sorted(
            {layer["source_id"] for layer in cue["layers"] if layer["type"] == "source"}
        )
        key = asset(
            "cue",
            name,
            cue,
            cue,
            ids,
            cue["frames"],
            partial(render_cue, cue, ports.sources.read_native),
        )
        bank["cues"][name] = {
            k: cue[k] for k in ("id", "intent", "loop") if k in cue
        } | {"asset_id": key}

    for name, score in project.docs["score"].items():
        music = bank["scores"][name] = ports.music.compile_score(score)
        for stem, row in sorted(music["stems"].items()):
            inputs = stem_inputs(score, stem)
            row["asset_id"] = asset(
                "stem",
                f"{name}/{stem}",
                score,
                inputs,
                stem_sources(inputs),
                music["frames"],
                partial(
                    ports.music.render_stem, score, stem, ports.sources.read_native
                ),
            )


def _scene(
    project: Project,
    root: Path,
    bank: Doc,
    keys: Doc,
    cache: Cache,
    ports: Ports,
    view: PinView | None,
) -> Path:
    name, scene = next(iter(project.docs["scene"].items()))
    mix = bank["mix"]
    assets = {
        key: {
            "asset_id": cue["asset_id"],
            "frames": bank["assets"][cue["asset_id"]]["frames"],
            "loop": cue.get("loop"),
        }
        for key, cue in bank["cues"].items()
    }
    buses = {key: [bus["priority"], bus["parent"]] for key, bus in mix["buses"].items()}
    key = keys["trace"] = digest(
        {
            "r": RENDERER_REV,
            "scene": scene,
            "events": bank["events"],
            "assets": assets,
            "scores": bank["scores"],
            "max_voices": mix["max_voices"],
            "buses": buses,
        }
    )
    if view and view.manifest.get("all"):
        if name not in view.traces:
            raise conflict(name, "Missing approved trace")
        trace = view.traces[name]
        keys["trace"] = digest([key, trace])
    else:
        if view and performance_events(view):
            key = keys["trace"] = digest(
                [key, sorted(performance_events(view)), view.traces.get(name)]
            )
        cached = cache.get_trace(key)
        if cached is None:
            cached = compile_trace(project, name, assets, bank["scores"], mix, ports)
            if view:
                cached = pinned_plays(view, name, cached, assets)
            cache.put_trace(key, cached)
        trace = cached
    relative = f"traces/{name}.json"
    _write(root / relative, trace)
    fields: Doc = {
        k: scene[k]
        for k in ("id", "frames", "seed", "listener", "emitters", "markers", "music")
        if k in scene
    }
    bank["scenes"][name] = dict(fields, trace=relative, trace_sha256=digest(trace))
    return root / relative


def build(
    project: Path,
    out: Path,
    target: str,
    pin: str | None = None,
    *,
    ports: Ports | None = None,
) -> Doc:
    """Validate the selected closure, then publish its manifest after all assets."""
    project, out = project.resolve(), out.resolve()
    ports = ports or default_ports(project)
    view = resolve_pin(project, pin) if pin is not None else None
    try:
        if view:
            loaded = pinned_project(project, target, view)
            ports = Ports(PinnedSources(view, ports.sources), ports.music)
        else:
            loaded = load_project(project, only=closure(project, target).keys())
    except TideError as exc:
        if exc.code == "PIN_CONFLICT":
            raise
        raise ValidationFailed([exc]) from exc
    errors = validate_project(loaded, ports, target)
    if errors:
        raise ValidationFailed(errors)
    records = source_records(closure(loaded, target).sources, ports.sources)
    bank = new_bank(loaded, target, records)
    cache = Cache(project / ".tide/cache")
    keys: Doc = {"cue": {}, "stem": {}}
    root = out / "bank"
    report = out / "build.json"
    result: Doc = {
        "target": target,
        "bank": str(root / "bank.json"),
        "build": str(report),
    }
    try:
        _audio(loaded, root, bank, keys, cache, ports, view)
        if loaded.docs["scene"]:
            result["trace"] = str(_scene(loaded, root, bank, keys, cache, ports, view))
        result["cache"] = cache.summary()
        result["affected_events"] = _affected(
            report, target, keys["cue"], bank["events"]
        )
        refs = (
            {key: view.manifest[key] for key in ("name", "categories", "refs")}
            if view
            else None
        )
        _write(report, dict(result, version=1, keys=keys, pin=refs))
        _write(Path(result["bank"]), bank)
    except OSError as exc:
        raise TideError(
            "IO_ERROR",
            str(exc.filename),
            str(exc),
            "Check disk space and write permissions.",
        ) from exc
    return result
