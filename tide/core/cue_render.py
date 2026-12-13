"""Render authored cues in memory using an injected native master reader."""

from collections.abc import Callable

import numpy as np

from tide.common import CHANNELS, SAMPLE_RATE, TideError
from tide.core import dsp
from tide.core.ports import Doc, Native


def _source(layer: Doc, path: str, read_source: Callable[[str], Native]) -> dsp.Samples:
    """Crop in native coordinates before any pitch or sample rate conversion."""
    rate, native = read_source(layer["source_id"])
    start, end = layer["start_native"], layer["end_native"]
    if not 0 <= start < end <= len(native):
        raise TideError(
            "BAD_REFERENCE",
            path + "/end_native",
            f"Invalid native interval [{start},{end})",
            f"Use 0 <= start < end <= {len(native)}.",
        )
    converted = dsp.resample_pitch(native[start:end], layer.get("pitch_st", 0), rate)
    frames = layer["frames"]
    result = np.zeros((frames, converted.shape[1]))
    result[: len(converted)] = converted[:frames]
    return result


def _layer(cue: Doc, index: int, read_source: Callable[[str], Native]) -> dsp.Samples:
    layer = cue["layers"][index]
    path = f"cue:{cue['id']}#/layers/{index}"
    frames = layer["frames"]
    attack, release = layer["attack_frames"], layer["release_frames"]
    if layer["offset_frame"] + frames > cue["frames"]:
        raise TideError(
            "INVALID_DOCUMENT",
            path + "/offset_frame",
            "Layer exceeds cue length",
            "Move or shorten the layer.",
        )
    if attack + release > frames:
        raise TideError(
            "INVALID_DOCUMENT",
            path + "/attack_frames",
            "Envelope exceeds layer length",
            "Shorten attack or release.",
        )

    pitch = layer.get("pitch_st", 0)
    if layer["type"] == "source":
        samples = _source(layer, path, read_source)
    elif layer["type"] == "noise":
        seed = dsp.layer_seed(cue["seed"], cue["id"], index)
        samples = dsp.noise(layer["color"], frames, seed, pitch)[:, None]
    else:
        factor = 2 ** (pitch / 12)
        hz = layer["hz"] * factor
        end_hz = layer.get("end_hz", layer["hz"]) * factor
        for field, frequency in (("hz", hz), ("end_hz", end_hz)):
            if frequency >= SAMPLE_RATE / 2:
                raise TideError(
                    "INVALID_DOCUMENT",
                    f"{path}/{field}",
                    "Oscillator reaches Nyquist",
                    "Reduce frequency or pitch.",
                )
        samples = dsp.oscillator(layer["wave"], frames, hz, end_hz)[:, None]

    if "lowpass_hz" in layer:
        samples = dsp.lowpass(samples, layer["lowpass_hz"])
    samples = dsp.apply_envelope(samples, attack, release, layer.get("decay_frames"))
    return dsp.pan_stereo(samples, layer.get("pan", 0)) * 10 ** (layer["gain_db"] / 20)


def render_cue(cue: Doc, read_source: Callable[[str], Native]) -> dsp.Audio:
    """Sum schema-validated layers in authored order, rounding once at delivery."""
    audio = np.zeros((cue["frames"], CHANNELS), dtype=np.float64)
    for index, layer in enumerate(cue["layers"]):
        samples = _layer(cue, index, read_source)
        start = layer["offset_frame"]
        audio[start : start + len(samples)] += samples
    if "loop" in cue:
        dsp.make_loopable(audio, cue["loop"], path=f"cue:{cue['id']}#/loop")
    return audio.astype(np.float32)
