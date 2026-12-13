"""Render a resolved trace from decoded stereo bank assets, without wet effects."""

from collections.abc import Iterator
from dataclasses import dataclass
from fractions import Fraction

import numpy as np
from scipy.signal import resample_poly

from tide.common import TideError
from tide.core.ducking import bus_gains, duck_envelope
from tide.core.spatial import RAMP, modulation, ramp, spatialize

__all__ = ["BankView", "MixResult", "duck_envelope", "render_scene"]


@dataclass
class BankView:
    events: dict[str, dict]
    cues: dict[str, dict]
    assets: dict[str, np.ndarray]
    scores: dict[str, dict]
    mix: dict

    def audio(self, cue: str) -> np.ndarray:
        return self.assets[self.cues[cue]["asset_id"]]


@dataclass
class MixResult:
    layers: dict[str, np.ndarray]
    pre_duck: dict[str, np.ndarray]
    mix: np.ndarray
    duck_gain: dict[str, np.ndarray]


def _sample(
    source: np.ndarray, frames: int, pitch: float | np.ndarray, loop: bool = False
) -> np.ndarray:
    """Use polyphase conversion for fixed pitch and a continuous cursor for updates."""
    if not frames:
        return source[:0]
    if not isinstance(pitch, np.ndarray):
        if pitch:
            ratio = Fraction(2 ** (-float(pitch) / 12)).limit_denominator(1000)
            source = resample_poly(
                source,
                ratio.numerator,
                ratio.denominator,
                axis=0,
                padtype="wrap" if loop else "constant",
            )
        if loop:
            return np.resize(source, (frames, 2))
        return source[:frames]

    cursor = np.zeros(frames)
    np.cumsum(2 ** (pitch[: frames - 1] / 12), out=cursor[1:])
    if loop:
        cursor %= len(source)
    else:
        cursor = cursor[: np.searchsorted(cursor, len(source))]
    index = cursor.astype(np.intp)
    next_index = (index + 1) % len(source) if loop else np.minimum(index + 1, len(source) - 1)
    return source[index] + (cursor - index)[:, None] * (source[next_index] - source[index])


def _voice(
    view: BankView, play: dict, actions: list[dict], listener: list, frames: int, steal: int | None
) -> np.ndarray:
    event = view.events[play["event_id"]]
    cue = view.cues[play["cue_id"]]
    if cue["asset_id"] != play["asset_id"]:
        raise TideError("BAD_REFERENCE", play["cue_id"], "Asset changed. Recompile the trace.")
    start = play["frame"]
    if steal is not None:
        frames = min(frames, steal + RAMP)
    pitch = modulation(play, event, actions, frames, "pitch_st")

    def read(source: np.ndarray, offset: int, end: int, loop: bool = False) -> np.ndarray:
        current = pitch[offset:end] if isinstance(pitch, np.ndarray) else pitch
        return _sample(source, end - offset, current, loop)

    source = view.assets[play["asset_id"]]
    if event["behavior"] == "one_shot":
        audio = read(source, 0, frames)
    else:
        stop = next((a["frame"] - start for a in actions if a["op"] == "stop"), frames)
        release = event["release_frames"]
        end = min(frames, stop + release)
        audio = np.zeros((frames, 2))
        offset = 0
        if "start_cue_id" in event:
            intro = read(view.audio(event["start_cue_id"]), 0, end)
            offset = len(intro)
            audio[:offset] = intro
        if offset < end and offset <= stop and not play.get("interrupted"):
            left, right = cue.get("loop") or (0, len(source))
            audio[offset:end] = read(source[left:right], offset, end, True)
        if stop < end:
            audio[stop:end] *= (1 - np.arange(end - stop) / release)[:, None]
        if end < frames and "release_cue_id" in event and (steal is None or steal >= end):
            tail = read(view.audio(event["release_cue_id"]), end, frames)
            audio[end : end + len(tail)] = tail
    db = modulation(play, event, actions, len(audio), "gain_db")
    gain = 10 ** (np.asarray(db) / 20)
    audio = audio * gain.reshape(-1, 1)
    if steal is not None and steal < len(audio):
        audio[steal:] *= (1 - np.arange(len(audio) - steal) / RAMP)[:, None]
    if event["spatial"]:
        audio = spatialize(audio, play, actions, listener, view.mix["spatial"])
    return audio


def _steals(plays: list[dict]) -> dict[int, int]:
    """Match the oldest remaining instance for coincident event/emitter/frame keys."""
    instances: dict[str, list[int]] = {}
    stolen = {}
    for i, play in enumerate(plays):
        if play.get("stolen"):
            victims = instances.get(play["stolen"])
            if not victims:
                raise TideError(
                    "BAD_REFERENCE", play["stolen"], "Unknown victim. Recompile the trace."
                )
            victim = victims.pop(0)
            stolen[victim] = play["frame"] - plays[victim]["frame"]
        key = f"{play['event_id']}@{play['emitter']}@{play['frame']}"
        instances.setdefault(key, []).append(i)
    return stolen


def _controls(trace: dict, play: dict, index: int) -> tuple[list, list[dict]]:
    """Find the listener at entry and keep only controls following this play."""
    listener = trace.get("listener", [0, 0, 0])
    actions = trace.get("actions", [])
    after = 0
    for i, action in enumerate(actions):
        if action["frame"] > play["frame"]:
            break
        if action["frame"] == play["frame"]:
            if action["op"] != "play" or any(action[k] != play[k] for k in ("event_id", "emitter")):
                continue
            if index:
                index -= 1
                continue
            after = i + 1
            break
        after = i + 1
    for action in actions[:after]:
        if action["op"] == "listener":
            listener = action["position"]
    return listener, [
        a
        for a in actions[after:]
        if a["op"] == "listener"
        or (
            a.get("emitter") == play["emitter"]
            and a.get("event_id", play["event_id"]) == play["event_id"]
        )
    ]


def _performance(
    source: np.ndarray, frames: int, sections: dict, initial: str, decisions: list[dict]
) -> np.ndarray:
    """Read each section up to the next transition plus its outgoing fade."""
    audio = np.zeros((frames, 2))
    entries = [(0, initial, 0)] + [
        (d["resolved_frame"], d["value"], d["fade_frames"])
        for d in decisions
        if d["kind"] == "section"
    ]
    # An interrupted crossfade still needs its outgoing signal during the next fade.
    ends = [frames] * len(entries)
    for i in range(len(entries) - 1, 0, -1):
        start, _, fade = entries[i]
        ends[i - 1] = min(ends[i], start + fade)
    for (start, name, fade), end in zip(entries, ends):
        section = sections[name]
        offset = section["start_frame"]
        length = section["end_frame"] - offset
        count = end - start
        samples = np.zeros((count, 2))
        indices = np.arange(count)
        if section["loop"]:
            indices %= length
        valid = indices < min(length, len(source) - offset)
        samples[valid] = source[offset + indices[valid]]
        overlap = min(count, fade)
        if overlap:
            weight = (np.arange(overlap) / fade)[:, None]
            samples[:overlap] *= weight
            samples[:overlap] += audio[start : start + overlap] * (1 - weight)
        audio[start:end] = samples
    return audio


def _stems(trace: dict, view: BankView) -> Iterator[tuple[str, str, np.ndarray]]:
    music = trace["music"]
    score = view.scores[music["score_id"]]
    frames = trace["frames"]
    sections = {s["id"]: s for s in score["sections"]}
    decisions = sorted(
        (d for d in trace["decisions"] if d["status"] == "applied"),
        key=lambda d: d["resolved_frame"],
    )
    if any(not 0 <= d["resolved_frame"] < frames for d in decisions):
        raise TideError(
            "INVALID_INPUT", "decisions", "Transition outside scene. Recompile the trace."
        )
    for name, stem in sorted(score["stems"].items()):
        threshold = stem["min_level"]
        level = np.full(frames, music["level"] >= threshold, dtype=float)
        for decision in decisions:
            if decision["kind"] == "level":
                ramp(
                    level,
                    decision["resolved_frame"],
                    decision["fade_frames"],
                    float(decision["value"] >= threshold),
                )
        if np.any(level):
            audio = _performance(
                view.assets[stem["asset_id"]], frames, sections, music["section"], decisions
            )
            audio *= (level * 10 ** (stem["gain_db"] / 20))[:, None]
            yield name, stem["bus"], audio


def render_scene(
    trace: dict, bank_view: BankView, profile: str, *, resolve_cache: object = None
) -> MixResult:
    """Mix accepted voices and audible stems in a deterministic dry signal path."""
    try:
        return _render(trace, bank_view, profile)
    except KeyError as exc:
        raise TideError(
            "BAD_REFERENCE", str(exc), "Missing playback data. Rebuild the bank."
        ) from exc


def _render(trace: dict, view: BankView, profile: str) -> MixResult:
    frames = trace["frames"]
    plays = [p for p in trace["plays"] if p["status"] == "played"]
    static, ducks = bus_gains(frames, plays, view.mix, profile)
    layers: dict[str, np.ndarray] = {}
    dry: dict[str, np.ndarray] = {}

    def add(name: str, bus: str, audio: np.ndarray, start: int = 0) -> None:
        if name not in layers:
            layers[name] = np.zeros((frames, 2), np.float32)
            dry[name] = np.zeros_like(layers[name])
        region = slice(start, start + len(audio))
        scaled = audio * static[bus]
        dry[name][region] += scaled
        layers[name][region] += scaled * ducks[bus][region, None]

    stolen = _steals(plays)
    counts: dict[tuple, int] = {}
    accepted = 0
    for play in trace["plays"]:
        start = play["frame"]
        key = (start, play["event_id"], play["emitter"])
        index = counts.get(key, 0)
        counts[key] = index + 1
        if play["status"] != "played":
            continue
        if not 0 <= start < frames:
            raise TideError("INVALID_INPUT", "plays", "Play outside scene. Recompile the trace.")
        listener, actions = _controls(trace, play, index)
        audio = _voice(view, play, actions, listener, frames - start, stolen.get(accepted))
        accepted += 1
        add(play["layer"], view.events[play["event_id"]]["bus"], audio, start)
    if trace.get("music"):
        for name, bus, audio in _stems(trace, view):
            add(name, bus, audio)
    total = np.zeros((frames, 2))
    for name in sorted(layers):
        total += layers[name]
    return MixResult(layers, dry, total.astype(np.float32), ducks)
