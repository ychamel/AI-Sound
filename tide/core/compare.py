"""Render aligned dry review tracks and measure their decoded PCM agreement."""

import json
import math
import re
from hashlib import sha256
from pathlib import Path

import numpy as np

from tide.common import (
    CHANNELS,
    SAMPLE_RATE,
    TideError,
    canonical_json,
    digest,
    pcm16_bytes,
    read_wav,
    sha256_file,
    write_wav,
)
from tide.common.constants import BANK_VERSION, ID_PATTERN
from tide.core.ducking import bus_gains
from tide.core.mixer import BankView, MixResult, render_scene
from tide.core.ports import Doc, Ports, default_ports

LSB = 1 / 32768


def _failed(path: Path, message: str) -> TideError:
    return TideError(
        "CHECK_FAILED",
        str(path),
        message,
        "Rebuild the bank and use a matching resolved trace.",
    )


def _read(path: Path) -> Doc:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise _failed(path, f"Invalid JSON: {exc}") from exc
    if not isinstance(doc, dict):
        raise _failed(path, "Expected a JSON object.")
    return doc


def _decode(root: Path, key: str, asset: Doc) -> np.ndarray:
    path = root / asset["path"]
    if (
        not path.resolve().is_relative_to(root)
        or key != asset["sha256"]
        or sha256_file(path) != key
    ):
        raise _failed(path, "Invalid asset path or WAV hash.")
    rate, audio = read_wav(path)
    if rate != SAMPLE_RATE or audio.shape != (asset["frames"], CHANNELS):
        raise _failed(path, "Asset dimensions disagree with the bank.")
    return audio


def _replay(bank: Doc, root: Path, explicit: Path | None) -> Doc:
    scenes = bank["scenes"]
    name = bank["target"].removeprefix("scene:")
    if name not in scenes:
        name = next(iter(scenes))
    scene = scenes[name]
    path = explicit or root / scene["trace"]
    if explicit is None and not path.resolve().is_relative_to(root):
        raise _failed(path, "Invalid scene path.")
    trace = _read(path)
    frames = trace["frames"]
    if (
        trace["scene_id"] != name
        or trace["version"] != 1
        or trace["sample_rate"] != SAMPLE_RATE
        or type(frames) is not int
        or frames != scene["frames"]
        or (explicit is None and digest(trace) != scene["trace_sha256"])
    ):
        raise _failed(path, "Scene identity, timing or trace hash mismatch.")
    for rows in (trace["actions"], trace["plays"], trace["markers"]):
        for row in rows:
            if type(row["frame"]) is not int or not 0 <= row["frame"] < frames:
                raise _failed(path, "Invalid replay frame.")
    if trace.get("music", {}).get("score_id") != scene.get("music", {}).get("score_id"):
        raise _failed(path, "Scene score does not match replay.")
    for decision in trace["decisions"]:
        request = decision["request_frame"]
        due = decision["due_frame"]
        if (
            not 0 <= request < frames
            or due < request
            or (
                decision["status"] == "applied"
                and (decision["resolved_frame"] != due or due >= frames)
            )
        ):
            raise _failed(path, "Inconsistent decision timing.")
    for play in trace["plays"]:
        event = bank["events"][play["event_id"]]
        if play["status"] == "dropped":
            continue
        cue = play["cue_id"]
        if (
            play["status"] != "played"
            or bank["cues"][cue]["asset_id"] != play["asset_id"]
            or play["asset_id"] not in bank["assets"]
            or not any(
                t["id"] == play["take_id"] and t["cue_id"] == cue
                for t in event["takes"]
            )
        ):
            raise _failed(path, "Play does not match a bank take and asset.")
    return trace


def _preview(target: str, view: BankView) -> MixResult:
    kind, name = target.split(":", 1)
    if kind == "score":
        score = view.scores[name]
        static, _ = bus_gains(score["frames"], [], view.mix, "A")
        layers = {
            key: view.assets[stem["asset_id"]]
            * 10 ** (stem["gain_db"] / 20)
            * static[stem["bus"]]
            for key, stem in score["stems"].items()
        }
    elif kind == "event":
        layers = {name: view.audio(view.events[name]["takes"][0]["cue_id"])}
    else:
        layers = {name: view.audio(name)}
    total = np.sum(list(layers.values()), axis=0, dtype=np.float64)
    return MixResult(layers, layers, np.asarray(total, dtype=np.float32), {})


def _db(value: float) -> float | None:
    return 20 * math.log10(value) if value else None


def _export(
    root: Path, profile: str, result: MixResult, tracks: Doc, metrics: Doc
) -> np.ndarray:
    mix = result.mix
    layers: Doc = {}
    hashes = metrics["layer_sha256"][profile] = {}
    dry = metrics["pre_duck_sha256"][profile] = {}
    total = np.zeros_like(mix, dtype=np.float64)
    for name, audio in result.layers.items():
        if not re.fullmatch(ID_PATTERN, name) or audio.shape != mix.shape:
            raise _failed(root, f"Invalid review layer {name}.")
        path = f"layers/{profile}_{name}.wav"
        if profile == "B" and metrics["identical_layers"][name]:
            path = tracks["A"]["layers"][name]
        else:
            write_wav(root / path, audio)
        layers[name] = path
        hashes[name] = sha256_file(root / path)
        dry[name] = sha256(pcm16_bytes(result.pre_duck[name])).hexdigest()
        total += read_wav(root / path)[1]

    filename = f"{profile}.wav"
    write_wav(root / filename, mix)
    decoded = read_wav(root / filename)[1]
    tracks[profile] = {"mix": filename, "layers": layers}
    error = int(np.max(np.abs(decoded - total)) / LSB)
    metrics["layer_sum_max_lsb"][profile] = error
    if error > len(layers):
        raise _failed(
            root / filename,
            f"Mix differs from layer sum by {error} LSB. Check clipping and gain.",
        )
    metrics["peak_dbfs"][profile] = _db(float(np.max(np.abs(mix))))
    metrics["rms_dbfs"][profile] = _db(
        float(np.sqrt(np.mean(np.square(mix, dtype=np.float64))))
    )
    metrics["overload_samples"][profile] = int(np.count_nonzero(np.abs(mix) >= 1))
    return decoded


def _envelopes(
    played: list[Doc], view: BankView, b: MixResult, metrics: Doc
) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Reconstruct the expected attenuation in dB from accepted trigger times."""
    frames = len(b.mix)
    inside = np.zeros(frames, dtype=bool)
    expected: dict[str, np.ndarray] = {}
    for rule in view.mix["profiles"]["B"]:
        bus = rule["bus"]
        attack = rule["attack_frames"]
        hold = attack + rule["hold_frames"]
        end = hold + rule["release_frames"]
        for play in played:
            if play["event_id"] != rule["trigger"]:
                continue
            start = play["frame"]
            region = slice(start, min(start + end, frames))
            inside[region] = True
            if bus not in expected:
                expected[bus] = np.zeros(frames)
            db = expected[bus][region]
            offsets = np.arange(len(db))
            depth = np.minimum(1, offsets / attack)
            depth = np.minimum(depth, (end - offsets) / (end - hold))
            np.minimum(db, depth * rule["depth_db"], out=db)
            points = [start + i for i in (0, attack, hold, end) if start + i < frames]
            metrics["gain_observations"].append(
                {
                    "bus": bus,
                    "frames": points,
                    "db": [_db(b.duck_gain[bus][i]) for i in points],
                }
            )

    return inside, expected


def _duck_proof(
    trace: Doc,
    view: BankView,
    a: MixResult,
    b: MixResult,
    metrics: Doc,
    root: Path,
    tracks: Doc,
) -> np.ndarray:
    """Check rendered gain and independently rounded playback tracks."""
    played = [p for p in trace["plays"] if p["status"] == "played"]
    inside, expected = _envelopes(played, view, b, metrics)
    routes = {p["layer"]: view.events[p["event_id"]]["bus"] for p in played}
    if trace.get("music"):
        stems = view.scores[trace["music"]["score_id"]]["stems"]
        routes.update({k: s["bus"] for k, s in stems.items()})
        metrics["silent_layers"] = sorted(stems.keys() - a.layers.keys())
    for name, audio in a.layers.items():
        route = routes[name]
        gain_db = np.zeros(len(a.mix))
        bus = route
        while bus is not None:
            if bus in expected:
                np.minimum(gain_db, expected[bus], out=gain_db)
            bus = view.mix["buses"][bus]["parent"]
        gain = 10 ** (gain_db / 20)
        if not np.allclose(gain, b.duck_gain[route], rtol=0, atol=1e-12):
            raise _failed(root, f"Incorrect duck envelope for {route}.")
        if not np.array_equal(audio, b.pre_duck[name]) or not np.allclose(
            audio * gain[:, None], b.layers[name], rtol=0, atol=LSB
        ):
            raise _failed(root, f"Incorrect dry layer or gain for {name}.")
        if not np.any(gain_db):
            if not metrics["identical_layers"][name]:
                raise _failed(root, f"Unducked layer changed: {name}.")
            continue
        left = read_wav(root / tracks["A"]["layers"][name])[1]
        right = read_wav(root / tracks["B"]["layers"][name])[1]
        predicted = np.rint(left * gain[:, None] / LSB)
        if np.max(np.abs(predicted - right / LSB)) > 1:
            raise _failed(root, f"Decoded gain mismatch for {name}.")
    return inside


def _review(root: Path, target: str, trace: Doc | None, view: BankView) -> Doc:
    if trace is None:
        a = b = _preview(target, view)
    else:
        a = render_scene(trace, view, "A")
        b = render_scene(trace, view, "B")
    if a.layers.keys() != b.layers.keys():
        raise _failed(root, "Different layer sets between profiles.")
    common = {"version": 1, "sample_rate": SAMPLE_RATE, "frames": len(a.mix)}
    tracks: Doc = {}
    metrics: Doc = dict(
        common,
        layer_sha256={},
        pre_duck_sha256={},
        layer_sum_max_lsb={},
        peak_dbfs={},
        rms_dbfs={},
        overload_samples={},
        wet_tails="none",
        silent_layers=[],
        gain_observations=[],
        identical_layers={
            k: np.array_equal(v, b.layers[k]) for k, v in a.layers.items()
        },
    )
    left = _export(root, "A", a, tracks, metrics)
    right = _export(root, "B", b, tracks, metrics)
    inside = (
        _duck_proof(trace, view, a, b, metrics, root, tracks)
        if trace
        else np.zeros(len(a.mix), bool)
    )
    different = left != right
    indices = np.flatnonzero(different.any(axis=1))
    window = np.flatnonzero(inside)
    metrics.update(
        window=[int(window[0]), int(window[-1]) + 1] if window.size else [0, 0],
        max_outside_delta=float(
            np.max(np.abs(a.mix[~inside] - b.mix[~inside]), initial=0)
        ),
        unequal_inside=int(np.count_nonzero(different[inside])),
        unequal_outside=int(np.count_nonzero(different[~inside])),
        first_diff_frame=int(indices[0]) if indices.size else None,
        last_diff_frame=int(indices[-1]) if indices.size else None,
    )
    review = dict(
        common,
        target=target,
        markers=trace["markers"] if trace else [],
        profiles=tracks,
        metrics="comparison.json",
    )
    paths = {}
    for key, name, doc in (
        ("metrics", "comparison.json", metrics),
        ("review", "review.json", review),
    ):
        path = root / name
        path.write_text(canonical_json(doc), encoding="utf-8")
        paths[key] = str(path)
    return paths


def compare(
    bank: Path, out: Path, trace: Path | None = None, *, ports: Ports | None = None
) -> Doc:
    """Write a replay or isolated target preview and return absolute manifest paths."""
    root = bank.resolve().parent
    try:
        doc = _read(bank)
        if doc["version"] != BANK_VERSION or doc["sample_rate"] != SAMPLE_RATE:
            raise _failed(bank, "Unsupported bank version or sample rate.")
        if trace and not doc["scenes"]:
            raise _failed(trace, "A replay requires a scene bank.")
        resolved = _replay(doc, root, trace) if doc["scenes"] else None
        assets = {key: _decode(root, key, row) for key, row in doc["assets"].items()}
        view = BankView(
            doc["events"],
            doc["cues"],
            assets,
            doc["scores"],
            doc["mix"],
            music=(ports or default_ports(root)).music,
        )
        return _review(out.resolve() / "review", doc["target"], resolved, view)
    except OSError as exc:
        raise TideError(
            "IO_ERROR",
            str(exc.filename),
            str(exc),
            "Check bank files and output permissions.",
        ) from exc
    except (KeyError, TypeError, ValueError, IndexError, AttributeError) as exc:
        raise _failed(trace or bank, f"Invalid bank or replay data: {exc}") from exc
