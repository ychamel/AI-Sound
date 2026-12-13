"""Deterministic synthesis, native-rate conversion and stereo layer processing."""

from fractions import Fraction
from hashlib import sha256
from math import ceil

import numpy as np
from numpy.typing import NDArray
from scipy import signal

from tide.common import CHANNELS, SAMPLE_RATE, TideError

Audio = NDArray[np.float32]
Samples = NDArray[np.float64]


def layer_seed(cue_seed: int, cue_id: str, index: int) -> int:
    """Derive an independent PCG64 stream for each authored layer."""
    key = f"{cue_seed}|{cue_id}|layer|{index}".encode()
    return int.from_bytes(sha256(key).digest()[:8], "big")


def oscillator(wave: str, frames: int, hz: float, end_hz: float) -> Samples:
    """Integrate a linear frequency glide and synthesize band-limited partials."""
    t = np.arange(frames) / SAMPLE_RATE
    slope = (end_hz - hz) * SAMPLE_RATE / frames
    phase = 2 * np.pi * t * (hz + 0.5 * slope * t)
    if wave == "sine":
        return np.sin(phase)

    # Keep the same partials across the glide to avoid switching clicks.
    # Cap work for sub-bass and leave a guard band above 20 kHz.
    last = max(1, min(256, int(20000 / max(hz, end_hz))))
    samples = np.zeros(frames)
    if wave == "saw":
        for k in range(1, last + 1):
            samples -= (2 / (np.pi * k)) * np.sin(k * phase)
    elif wave == "square":
        for k in range(1, last + 1, 2):
            samples += (4 / (np.pi * k)) * np.sin(k * phase)
    else:
        for k in range(1, last + 1, 2):
            samples += (-1) ** (k // 2) * (8 / (np.pi * k) ** 2) * np.sin(k * phase)
    return samples


def _ratio(rate: int, st: float) -> Fraction:
    return Fraction(SAMPLE_RATE / rate * 2 ** (-st / 12)).limit_denominator(4000)


def resample_pitch(x: np.ndarray, st: float, rate: int = SAMPLE_RATE) -> Audio:
    """Combine pitch and native-to-delivery conversion in one polyphase pass."""
    ratio = _ratio(rate, st)
    return np.asarray(
        signal.resample_poly(x, ratio.numerator, ratio.denominator, axis=0),
        dtype=np.float32,
    )


def noise(color: str, frames: int, seed: int, pitch_st: float) -> Samples:
    """Color seeded noise, resample for pitch_st, then normalize to unit RMS before gain."""
    count = ceil(frames / _ratio(SAMPLE_RATE, pitch_st))
    rng = np.random.Generator(np.random.PCG64(seed))
    x = rng.standard_normal(count)
    if color == "pink":
        spectrum = np.fft.rfft(x)
        spectrum /= np.sqrt(np.maximum(1, np.arange(len(spectrum))))
        x = np.fft.irfft(spectrum, n=count)
    elif color == "brown":
        # Leaky integration rolls off the random walk below the audible band.
        x = signal.lfilter([1.0], [1.0, -0.999], x)
    if pitch_st:
        x = resample_pitch(x, pitch_st)[:frames].astype(np.float64)
    return x / np.sqrt(np.mean(x**2))


def pan_stereo(x: Samples, pan: float) -> Samples:
    """Constant-power pan for mono, stereo balance with unity at center.

    Wider sources are averaged to mono before panning.
    """
    if x.shape[1] == CHANNELS:
        gains = np.cos(np.pi / 2 * np.array([max(0, pan), min(0, pan)]))
        return x * gains
    angle = (pan + 1) * np.pi / 4
    return x.mean(axis=1, keepdims=True) * [np.cos(angle), np.sin(angle)]


def lowpass(x: Samples, hz: float) -> Samples:
    """Filter each channel with a causal second-order Butterworth low-pass."""
    sos = signal.butter(2, hz, fs=SAMPLE_RATE, output="sos")
    return signal.sosfilt(sos, x, axis=0)


def apply_envelope(
    x: Samples, attack: int, release: int, decay: int | None = None
) -> Samples:
    """Attack from zero, decay by 60 dB per decay interval, release to zero."""
    gain = np.ones(len(x))
    if attack:
        gain[:attack] = np.arange(attack) / attack
    if decay:
        gain[attack:] = 10.0 ** (-3 * np.arange(len(x) - attack) / decay)
    if release:
        gain[-release:] *= np.arange(release - 1, -1, -1) / release
    return x * gain[:, None]


def make_loopable(
    audio: Samples, loop: list[int], fade_frames: int = 2400, *, path: str = "loop"
) -> Samples:
    """Crossfade the loop tail into available preroll without moving either endpoint."""
    start, end = loop
    if not 0 <= start < end <= len(audio):
        raise TideError(
            "BAD_LOOP",
            path,
            f"Invalid loop [{start},{end})",
            f"Use 0 <= start < end <= {len(audio)}.",
        )
    fade = min(fade_frames, start, (end - start) // 4)
    if fade:
        angle = (np.arange(1, fade + 1) * (np.pi / (2 * fade)))[:, None]
        tail = audio[end - fade : end]
        tail[:] = tail * np.cos(angle) + audio[start - fade : start] * np.sin(angle)
    return audio
