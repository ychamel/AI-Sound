"""Spatial and parameter automation for sounding event voices."""

import math

import numpy as np

RAMP = 480


def ramp(values: np.ndarray, frame: int, length: int, target: float | np.ndarray) -> None:
    """Retarget an envelope from its current value, including during a fade."""
    if frame >= len(values):
        return
    end = min(frame + length, len(values))
    if length:
        fraction = np.arange(end - frame) / length
        if values.ndim == 2:
            fraction = fraction[:, None]
        values[frame:end] = values[frame] + fraction * (target - values[frame])
    values[end:] = target


def _channels(position: list, listener: list, spatial: dict) -> np.ndarray:
    distance = math.dist(position, listener)
    reference = spatial["reference_m"]
    gain = reference / max(reference, min(distance, spatial["max_m"]))
    pan = (position[0] - listener[0]) / distance if distance else 0.0
    angle = (max(-1.0, min(1.0, pan)) + 1) * math.pi / 4
    return gain * np.array([math.cos(angle), math.sin(angle)])


def spatialize(
    audio: np.ndarray, play: dict, actions: list[dict], listener: list, spatial: dict
) -> np.ndarray:
    """Downmix to mono and ramp stereo channel gains on listener or emitter motion."""
    position = play["position"]
    gains = np.empty((len(audio), 2))
    gains[:] = _channels(position, listener, spatial)
    for action in actions:
        if action["op"] == "listener":
            listener = action["position"]
        elif action["op"] == "move" and action["emitter"] == play["emitter"]:
            position = action["position"]
        else:
            continue
        ramp(gains, action["frame"] - play["frame"], RAMP, _channels(position, listener, spatial))
    return audio.mean(axis=1, keepdims=True) * gains


def modulation(
    play: dict, event: dict, actions: list[dict], frames: int, target: str
) -> float | np.ndarray:
    """Apply parameter deltas to the already modulated initial trace value."""
    initial = play.get(target, 0.0)
    changes: dict[int, float] = {}
    for mod in event.get("modulation", []):
        if mod["target"] != target:
            continue
        name = mod["parameter"]
        domain = event["parameters"][name]
        previous = play["params"].get(name, domain["default"])
        low, high = mod["range"]
        slope = (high - low) / (domain["max"] - domain["min"])
        for action in actions:
            if action["op"] != "update" or name not in action["params"]:
                continue
            value = action["params"][name]
            frame = action["frame"] - play["frame"]
            changes[frame] = changes.get(frame, 0.0) + (value - previous) * slope
            previous = value
    if not changes:
        return initial
    values = np.full(frames, initial, dtype=float)
    for frame in sorted(changes):
        initial += changes[frame]
        ramp(values, frame, RAMP, initial)
    return values
