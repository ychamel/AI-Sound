"""Cue-level checks using native arrays and no external store."""

import numpy as np
import pytest

from tide.common import SAMPLE_RATE, TideError
from tide.core.cue_render import render_cue
from tide.core.ports import Doc, Native

BASE = {
    "offset_frame": 0,
    "frames": 4800,
    "attack_frames": 0,
    "release_frames": 0,
    "gain_db": 0,
}
BED = dict(BASE, type="noise", color="pink", gain_db=-20)
TONE = dict(BASE, type="osc", wave="sine", hz=400)
SOURCE = dict(
    BASE, type="source", source_id="a" * 64, start_native=100, end_native=19300
)


def cue(*layers: Doc, **changes: object) -> Doc:
    return {
        "version": 1,
        "kind": "cue",
        "id": "surf",
        "seed": 17,
        "intent": "bed",
        "frames": 4800,
        "layers": list(layers),
    } | changes


def unused(source_id: str) -> Native:
    raise AssertionError(source_id)


def test_repeatable_independent_noise() -> None:
    doc = cue(BED)
    audio = render_cue(doc, unused)
    assert audio.shape == (4800, 2) and audio.dtype == np.float32
    assert np.isfinite(audio).all()
    np.testing.assert_array_equal(audio, render_cue(doc, unused))
    for change in ({"id": "wind"}, {"seed": 18}):
        assert not np.array_equal(audio, render_cue(doc | change, unused))
    layered = render_cue(cue(BED, dict(BED, offset_frame=2400, frames=2400)), unused)
    np.testing.assert_array_equal(layered[:2400], audio[:2400])
    assert not np.array_equal(layered[2400:], audio[2400:])


def test_pitched_glide_offset_gain_and_sum_without_limiter() -> None:
    layer = dict(
        TONE, frames=2400, offset_frame=100, pitch_st=12, end_hz=600, pan=-1, gain_db=-3
    )
    audio = render_cue(cue(layer, layer), unused)
    t = np.arange(2400) / SAMPLE_RATE
    expected = (
        2 * 10 ** (-3 / 20) * np.sin(2 * np.pi * (800 * t + 400 * t**2 / (2 * 0.05)))
    )
    np.testing.assert_allclose(audio[100:2500, 0], expected, atol=1e-6)
    np.testing.assert_array_equal(audio[:100], 0)
    np.testing.assert_array_equal(audio[2500:], 0)
    np.testing.assert_array_equal(audio[:, 1], 0)
    assert 1 < audio.max() <= 2 * 10 ** (-3 / 20) + 1e-6


@pytest.mark.parametrize(
    ("hz", "pitch", "expected"), [(1000, 12, 2000), (40000, -12, 20000)]
)
def test_native_pitch(hz: int, pitch: int, expected: int) -> None:
    native = np.zeros((19400, 1))
    native[100:19300, 0] = np.sin(2 * np.pi * hz * np.arange(19200) / 96000)

    def read(source_id: str) -> Native:
        assert source_id == SOURCE["source_id"]
        return 96000, native

    audio = render_cue(cue(dict(SOURCE, pitch_st=pitch)), read)
    spectrum = abs(np.fft.rfft(audio[:, 0]))
    assert spectrum.argmax() * 10 == pytest.approx(expected, rel=0.005)
    assert spectrum.max() > 1000


def test_source_crop_padding_and_envelope() -> None:
    source = np.arange(12, dtype=float).reshape(6, 2) / 12
    layer = dict(SOURCE, start_native=1, end_native=5, attack_frames=2)
    audio = render_cue(cue(layer), lambda _: (48000, source))
    np.testing.assert_allclose(
        audio[:4], source[1:5] * np.array([0, 0.5, 1, 1])[:, None]
    )
    np.testing.assert_array_equal(audio[4:], 0)


def test_noise_loop_seam() -> None:
    audio = render_cue(cue(BED, loop=[1200, 4600]), unused)
    step = np.median(abs(np.diff(audio, axis=0)))
    for frame in (1199, 1200):
        assert abs(audio[4599] - audio[frame]).max() < 3 * step


@pytest.mark.parametrize("loop", [[0, 4801], [240, 240], [400, 100]])
def test_bad_loop(loop: list[int]) -> None:
    with pytest.raises(TideError) as error:
        render_cue(cue(BED, loop=loop), unused)
    assert (error.value.code, error.value.path) == ("BAD_LOOP", "cue:surf#/loop")


@pytest.mark.parametrize(
    ("layer", "field", "code"),
    [
        (dict(TONE, offset_frame=1), "offset_frame", "INVALID_DOCUMENT"),
        (dict(TONE, hz=12000, pitch_st=12), "hz", "INVALID_DOCUMENT"),
        (dict(TONE, end_hz=13000, pitch_st=12), "end_hz", "INVALID_DOCUMENT"),
        (dict(TONE, attack_frames=4801), "attack_frames", "INVALID_DOCUMENT"),
        (SOURCE, "end_native", "BAD_REFERENCE"),
        (dict(SOURCE, end_native=100), "end_native", "BAD_REFERENCE"),
    ],
)
def test_invalid_layer(layer: Doc, field: str, code: str) -> None:
    with pytest.raises(TideError) as error:
        render_cue(cue(layer), lambda _: (48000, np.zeros((200, 1))))
    assert (error.value.code, error.value.path) == (code, f"cue:surf#/layers/0/{field}")


def test_native_crop_excludes_filter_bleed_from_neighbors() -> None:
    native = np.ones((19400, 2))
    native[100:19300] = 0
    audio = render_cue(cue(SOURCE), lambda _: (96000, native))
    np.testing.assert_array_equal(audio, 0)


def test_loop_at_zero_preserves_authored_audio() -> None:
    audio = render_cue(cue(BED), unused)
    np.testing.assert_array_equal(audio, render_cue(cue(BED, loop=[0, 4800]), unused))
