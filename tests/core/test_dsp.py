"""Numerical contracts for procedural layers and seam treatment."""

import numpy as np
import pytest

from tide.common import SAMPLE_RATE
from tide.core.dsp import (
    apply_envelope,
    layer_seed,
    lowpass,
    make_loopable,
    noise,
    oscillator,
    pan_stereo,
)


def test_layer_seed() -> None:
    assert layer_seed(17, "surf", 0) == 0x21213AD2F4CC6230
    assert layer_seed(17, "surf", 1) != layer_seed(17, "surf", 0)


@pytest.mark.parametrize("color", ["white", "pink", "brown"])
def test_noise_rms_pitch_and_spectrum(color: str) -> None:
    x = noise(color, 48001, 17, 0)
    shifted = noise(color, 48001, 17, -7)
    assert x.shape == shifted.shape == (48001,)
    assert not np.array_equal(x, shifted)
    for samples in (x, shifted, noise(color, 1, 17, 0)):
        assert np.mean(samples**2) == pytest.approx(1)
    power = abs(np.fft.rfft(x)) ** 2
    ratio = power[200:400].mean() / power[2000:4000].mean()
    assert ratio == pytest.approx(
        {"white": 1, "pink": 10, "brown": 100}[color], rel=0.4
    )


@pytest.mark.parametrize("wave", ["saw", "square", "triangle"])
def test_band_limited_harmonics(wave: str) -> None:
    spectrum = abs(np.fft.rfft(oscillator(wave, SAMPLE_RATE, 3000, 3000)))
    assert spectrum.argmax() == 3000
    assert spectrum[20001:].max() < spectrum.max() * 1e-3
    assert spectrum[9000] / spectrum[3000] == pytest.approx(
        1 / 9 if wave == "triangle" else 1 / 3
    )
    if wave != "saw":
        assert spectrum[6000] < spectrum.max() * 1e-6


def test_attack_decay_release() -> None:
    samples = np.ones((10, 2))
    expected = [0, 0.25, 0.5, 0.75, 1, 0.1, 0.01, 0.001, 0.00005, 0]
    np.testing.assert_allclose(apply_envelope(samples, 4, 2, 3)[:, 0], expected)


def test_channel_power_and_balance() -> None:
    mono = np.ones((3, 1))
    for pan in (-1, -0.3, 0, 0.5, 1):
        stereo = pan_stereo(mono, pan)
        np.testing.assert_allclose(np.sum(stereo**2, axis=1), 1)
    source = np.array([[1.0, -0.25]])
    np.testing.assert_allclose(pan_stereo(source, 0), source)
    np.testing.assert_allclose(pan_stereo(source, 1), [[0, -0.25]], atol=1e-12)


def test_butterworth_cutoff() -> None:
    x = np.sin(2 * np.pi * 1000 * np.arange(4800) / SAMPLE_RATE)
    filtered = lowpass(np.column_stack((x, -x)), 1000)
    np.testing.assert_allclose(filtered[:, 0], -filtered[:, 1])
    assert np.mean(filtered[480:] ** 2) == pytest.approx(0.25)


@pytest.mark.parametrize(
    ("start", "end", "fade"), [(0, 10, 0), (1, 12, 1), (6, 14, 2), (3000, 15000, 2400)]
)
def test_loop_uses_only_available_preroll(start: int, end: int, fade: int) -> None:
    audio = np.zeros((end + 2, 2))
    audio[:start, 0] = 1
    audio[start:, 1] = 1
    original = audio.copy()
    result = make_loopable(audio, [start, end])
    np.testing.assert_array_equal(result[: end - fade], original[: end - fade])
    np.testing.assert_array_equal(result[end:], original[end:])
    np.testing.assert_allclose(np.sum(result**2, axis=1), 1)
    if fade:
        np.testing.assert_allclose(result[end - 1], original[start - 1], atol=1e-12)
