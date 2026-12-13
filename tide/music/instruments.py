"""Validate music patches and render deterministic stereo notes with release tails."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from tide.common import TideError

from . import _dsp

Doc = dict[str, Any]
ARTICULATIONS = ("normal", "soft", "accent", "staccato", "legato")

# Each entry gives minimum, maximum and default.
_SETTINGS: dict[str, dict[str, tuple[float, float, float]]] = {
    "pluck": {"decay_s": (0.2, 8, 1.6), "brightness": (0, 1, 0.5)},
    "bronze": {
        "decay_s": (0.3, 10, 3.5),
        "strike": (0, 1, 0.6),
        "inharmonic": (0.5, 1.5, 1),
    },
    "pad": {
        "attack_s": (0.01, 4, 0.6),
        "release_s": (0.01, 4, 1.2),
        "detune_cents": (0, 50, 7),
        "brightness": (0, 1, 0.4),
    },
    "sub": {
        "attack_s": (0.002, 1, 0.01),
        "release_s": (0.01, 2, 0.15),
        "drive": (0, 1, 0.2),
    },
    "sampler": {"attack_s": (0, 2, 0.005), "release_s": (0.01, 4, 0.3)},
}


def _pointer(key: str) -> str:
    return key.replace("~", "~0").replace("/", "~1")


def _settings(
    name: str, instrument: Doc, records: dict[str, Doc] | None
) -> dict[str, float]:
    path = f"#/instruments/{_pointer(name)}"
    patch = instrument.get("patch")
    if not isinstance(patch, str) or patch not in _SETTINGS:
        raise TideError(
            "INVALID_DOCUMENT",
            path + "/patch",
            "Unknown patch",
            "Choose " + ", ".join(_SETTINGS),
        )
    limits = dict(_SETTINGS[patch], pan=(-1.0, 1.0, 0.0))
    values = {key: default for key, (_, _, default) in limits.items()}
    settings = instrument.get("settings", {})
    if not isinstance(settings, dict):
        raise TideError(
            "INVALID_DOCUMENT", path + "/settings", "Invalid settings", "Use an object"
        )
    for key, value in settings.items():
        field = path + "/settings/" + _pointer(str(key))
        if key not in limits:
            raise TideError(
                "INVALID_DOCUMENT", field, "Unknown setting", "Remove this setting"
            )
        low, high, _ = limits[key]
        if type(value) not in (int, float) or not low <= value <= high:
            raise TideError(
                "INVALID_DOCUMENT",
                field,
                "Invalid setting",
                f"Use a number in [{low}, {high}]",
            )
        values[key] = value
    if patch == "sampler":
        source = instrument.get("source_id")
        if (
            not isinstance(source, str)
            or not source
            or (records is not None and source not in records)
        ):
            raise TideError(
                "MISSING_SOURCE",
                path + "/source_id",
                "Unknown sample",
                "Use a registered source ID",
            )
        root = instrument.get("root_midi")
        if type(root) is not int or not 0 <= root <= 127:
            raise TideError(
                "INVALID_DOCUMENT",
                path + "/root_midi",
                "Invalid root",
                "Use a MIDI integer in [0, 127]",
            )
    else:
        for key in ("source_id", "root_midi"):
            if key in instrument:
                raise TideError(
                    "INVALID_DOCUMENT",
                    path + "/" + key,
                    "Sampler field",
                    "Remove it or use sampler",
                )
    return values


def validate_instrument(name: str, instrument: Doc, records: dict[str, Doc]) -> None:
    """Raise TideError with the instrument pointer for a defective patch."""
    _settings(name, instrument, records)


def _gated_envelope(frames: int, gate: int, attack: float) -> np.ndarray:
    # Release from the actual level reached even if key-up interrupts the attack.
    rising = np.minimum(np.arange(gate) / max(1, attack), 1.0)
    falling = np.linspace(rising[-1], 0, frames - gate)
    return np.concatenate((rising, falling))


def render_note(
    instrument: Doc,
    *,
    midi: int,
    velocity: float,
    duration_frames: int,
    articulation: str,
    seed: int,
    read_source: _dsp.Reader | None = None,
    rate: int = 48_000,
) -> np.ndarray:
    """Render one stereo note, retaining silence through the nominal duration."""
    settings = _settings("note", instrument, None)
    patch = instrument["patch"]
    if (
        articulation not in ARTICULATIONS
        or not 0 <= velocity <= 1
        or not 0 <= midi <= 127
        or duration_frames <= 0
        or rate <= 0
    ):
        raise TideError(
            "INVALID_INPUT",
            "#/note",
            "Invalid note",
            "Check articulation, velocity, pitch, duration and rate",
        )
    velocity = min(1.0, velocity * {"soft": 0.7, "accent": 1.25}.get(articulation, 1))
    hz = 440 * 2 ** ((midi - 69) / 12)
    gate = max(
        1,
        round(duration_frames * {"staccato": 0.5, "legato": 1.1}.get(articulation, 1)),
    )

    if patch in ("pluck", "bronze"):
        frames = math.ceil(settings["decay_s"] * 80 / 60 * rate)
        t = np.arange(frames) / rate
        decay = -np.log(1000) * t / settings["decay_s"]
        audio = _dsp.ringing(patch, t, hz, rate, settings, seed, decay)
        envelope = np.minimum(t / 0.002, 1) * np.exp(decay)
        if articulation == "staccato":
            envelope *= np.clip(1 - (t - gate / rate) / 0.02, 0, 1)
    else:
        frames = gate + math.ceil(settings["release_s"] * rate)
        attack = settings["attack_s"] * rate * (2 if articulation == "soft" else 1)
        envelope = _gated_envelope(frames, gate, attack)
        if patch == "sampler":
            audio = _dsp.sample(
                read_source,
                instrument["source_id"],
                midi - instrument["root_midi"],
                rate,
            )
            # Taper a sample that runs out before the release finishes.
            length = min(frames, len(audio))
            audio = audio[:length]
            envelope = envelope[:length]
            fade = min(length, max(1, round(rate * 0.002)))
            envelope[-fade:] *= np.linspace(1, 0, fade)
        else:
            audio = _dsp.sustained(patch, np.arange(frames) / rate, hz, rate, settings)

    result = np.zeros((max(frames, duration_frames), 2), dtype=np.float32)
    envelope[-1] = 0
    if not velocity or not envelope.any():
        return result
    # Remove DC inside the envelope so silence and both endpoints stay exact.
    signal = audio * envelope[:, None]
    signal -= envelope[:, None] * (signal.sum(axis=0) / envelope.sum())
    peak = float(np.abs(signal).max())
    if peak:
        # Preserve sample dynamics and the resampler's stopband attenuation.
        gain = 0.86 / peak
        if patch == "sampler":
            gain = min(gain, 1)
        angle = (settings["pan"] + 1) * math.pi / 4
        signal *= gain * velocity**1.5 * np.array([math.cos(angle), math.sin(angle)])
        result[: len(signal)] = signal
    return result
