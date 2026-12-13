"""T3b acceptance: single-note patch rendering (pure DSP)."""

from __future__ import annotations

import music_fixtures as fx
import numpy as np
import pytest

from tide.common import TideError
from tide.music.instruments import render_note, validate_instrument

DUR = 24_000  # half a second
PATCHES = ["pluck", "pad", "bronze", "sub"]


def note(
    patch: str,
    midi: int = 57,
    velocity: float = 0.8,
    articulation: str = "normal",
    seed: int = 1,
    **settings,
):
    return render_note(
        {"patch": patch, "settings": settings},
        midi=midi,
        velocity=velocity,
        duration_frames=DUR,
        articulation=articulation,
        seed=seed,
    )


def peak_hz(audio: np.ndarray, lo: float = 50, hi: float = 2000) -> float:
    mono = (
        audio[:48_000, 0]
        if len(audio) >= 48_000
        else np.pad(audio[:, 0], (0, 48_000 - len(audio)))
    )
    spec = np.abs(np.fft.rfft(mono * np.hanning(len(mono))))
    freqs = np.fft.rfftfreq(len(mono), 1 / 48_000)
    band = (freqs >= lo) & (freqs <= hi)
    return float(freqs[band][np.argmax(spec[band])])


@pytest.mark.parametrize("patch", PATCHES)
def test_note_is_stereo_float32_finite_deterministic_with_a_release_tail(patch):
    a, b = note(patch), note(patch)
    assert (
        a.dtype == np.float32
        and a.ndim == 2
        and a.shape[1] == 2
        and np.isfinite(a).all()
    )
    assert np.array_equal(a, b)
    assert len(a) > DUR and 0.01 < np.abs(a).max() <= 1.0
    assert abs(float(a.mean())) < 1e-3


@pytest.mark.parametrize("patch", PATCHES)
def test_seed_changes_noise_only_patches_stay_equal_in_pitch(patch):
    a, c = note(patch, seed=1), note(patch, seed=2)
    assert abs(peak_hz(a) - peak_hz(c)) < 1.0


@pytest.mark.parametrize("midi,hz", [(45, 110.0), (57, 220.0), (69, 440.0)])
def test_sub_patch_fundamental_follows_midi(midi, hz):
    assert abs(peak_hz(note("sub", midi=midi), 50, 1000) - hz) < 1.5


@pytest.mark.parametrize("patch", PATCHES)
def test_velocity_and_gain_scale_loudness_monotonically(patch):
    quiet, loud = note(patch, velocity=0.3), note(patch, velocity=1.0)
    assert np.abs(loud).max() > np.abs(quiet).max() * 1.2


def test_staccato_stops_early_and_legato_rings_past_the_nominal_end():
    rms = lambda a, lo, hi: float(np.sqrt(np.mean(a[lo:hi, 0] ** 2)))
    normal, stac, leg = (
        note("pad", articulation=a, attack_s=0.02, release_s=0.05)
        for a in ("normal", "staccato", "legato")
    )
    assert rms(stac, DUR // 2 + 4800, DUR) < 0.05 * rms(normal, 2400, DUR // 2)
    assert len(leg) >= len(normal)


def test_pluck_decays_and_pad_attack_is_slower_than_pluck():
    p, d = note("pluck", decay_s=0.5), note("pad", attack_s=0.5)
    env = lambda a, n: float(np.abs(a[:n]).max())
    assert env(p, 480) > 4 * env(d, 480)
    assert np.abs(p[-4800:]).max() < 0.2 * np.abs(p[:4800]).max()


def test_validate_instrument_accepts_defaults_and_rejects_with_pointers():
    validate_instrument(
        "harp", {"patch": "pluck", "settings": {"decay_s": 2.0, "brightness": 0.4}}, {}
    )
    for bad, pointer in [
        ({"patch": "kazoo"}, "/patch"),
        ({"patch": "pluck", "settings": {"nope": 1}}, "/settings/nope"),
        ({"patch": "pluck", "settings": {"decay_s": 99}}, "/settings/decay_s"),
        ({"patch": "pluck", "settings": {"brightness": "x"}}, "/settings/brightness"),
    ]:
        with pytest.raises(TideError) as exc:
            validate_instrument("harp", bad, {})
        assert (
            exc.value.code == "INVALID_DOCUMENT"
            and pointer in exc.value.path
            and exc.value.hint
        )


def test_sampler_requires_a_known_source_and_root_pitch():
    rec = fx.records()
    validate_instrument(
        "bell", {"patch": "sampler", "source_id": fx.SID_SAMPLE, "root_midi": 60}, rec
    )
    with pytest.raises(TideError) as exc:
        validate_instrument(
            "bell", {"patch": "sampler", "source_id": "c3" * 32, "root_midi": 60}, rec
        )
    assert exc.value.code == "MISSING_SOURCE"
    with pytest.raises(TideError) as exc:
        validate_instrument(
            "bell", {"patch": "sampler", "source_id": fx.SID_SAMPLE}, rec
        )
    assert exc.value.code == "INVALID_DOCUMENT" and "root_midi" in exc.value.path


def sampler(midi: int) -> np.ndarray:
    return render_note(
        {"patch": "sampler", "source_id": fx.SID_SAMPLE, "root_midi": 60},
        midi=midi,
        velocity=1.0,
        duration_frames=24_000,
        articulation="normal",
        seed=1,
        read_source=fx.read_source,
    )


def level_db(audio: np.ndarray, hz: float) -> float:
    mono = audio[2400 : 2400 + 16_384, 0]
    spec = np.abs(np.fft.rfft(mono * np.hanning(len(mono)))) / len(mono)
    k = round(hz * len(mono) / 48_000)
    return 20 * np.log10(spec[k - 3 : k + 4].max() + 1e-12)


def test_sampler_pitches_from_the_native_rate_so_high_partials_survive_a_downward_shift():
    down = sampler(48)  # one octave down: 1 kHz -> 500 Hz, 30 kHz -> 15 kHz
    assert (
        level_db(down, 500) > -40 and level_db(down, 15_000) > level_db(down, 500) - 12
    )
    same = sampler(60)
    assert (
        level_db(same, 1000) > -40
        and level_db(same, 20_000) < level_db(same, 1000) - 60
    )  # 30 kHz is beyond 48 kHz Nyquist


def test_sampler_upward_shift_filters_what_would_alias():
    up = sampler(72)  # 1 kHz -> 2 kHz; 30 kHz -> 60 kHz must vanish, not fold down
    assert level_db(up, 2000) > -40
    for alias in (12_000, 18_000):
        assert level_db(up, alias) < level_db(up, 2000) - 60


def test_sampler_is_stereo_and_deterministic():
    a, b = sampler(55), sampler(55)
    assert a.shape[1] == 2 and a.dtype == np.float32 and np.array_equal(a, b)
