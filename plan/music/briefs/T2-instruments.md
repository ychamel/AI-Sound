# T2 · Instrument patches and the native-first sampler (mid worker)

**Goal.** Deterministic NumPy/SciPy patches that make the score sound like the Tide Gate: ancient, salt-worn stone, spare and resonant, not generic. The five patches below must be usable for a calm minor-mode motif (pluck, bronze), a drone (pad), a low pulse (sub) and a sample (sampler).

**Files you own.** `tide/music/instruments.py` (you may add private modules `tide/music/_dsp.py` if it keeps files readable; no other files).

**Acceptance tests (must pass unchanged).** `tests/music/test_instruments.py`.

**Depends on.** Nothing. T4 (validation) uses `validate_instrument` and `ARTICULATIONS`; T5 (render) uses `render_note`.

**Sound quality.** Judge by ear-proxies you can measure (spectra, envelopes) and keep notes short in your report: what makes each patch distinct. No clipping, no clicks at note start/end (envelopes begin and end at exactly 0), no DC. Cheap enough to render a 30 s, ~200-note stem in a few seconds: vectorize partials, no per-sample Python loops.

## Common rules (every music task)

* Package `tide.music` in `tide/music/`; the public surface is re-exported by `tide/music/__init__.py` (already written, do not edit). Imports allowed: `tide.common` (`TideError`, `digest`, `read_wav`, `write_wav`, `sha256_file`, constants `SAMPLE_RATE`, `PPQ`), NumPy, SciPy, stdlib, and other `tide.music` modules named in your brief. Never import `tide.core`, `tide.store`, `tide.ops` or anything with torch/inference deps. No import-time I/O or process-global state.
* Buffers: finite NumPy `(frames, 2)` float32 at 48 000 Hz. Native sources are `(rate, float32 frames x channels)` from `tide.common.read_wav`.
* Errors: raise `tide.common.TideError(code, path, message, hint)`. Use only the shared codes `INVALID_INPUT` (bad argument), `INVALID_DOCUMENT` (semantic score defect), `BAD_REFERENCE` (unknown id), `BAD_ROUTE` (unknown bus), `MISSING_SOURCE` (source absent or unusable). A score defect path is `score:<score id>#<json pointer>` (e.g. `score:causeway#/stems/score/parts/0/motif`); a hint says how to fix it.
* Determinism: same inputs give identical bytes. Never use `random`, the global NumPy RNG, `hash()`, time, paths or iteration order of sets as entropy. A note's random stream is `numpy.random.Generator(PCG64(int(digest([score_seed, stem_id, part_index, note_index])[:8], 16)))`; changing one note or stem never changes another.
* Units: integer ticks at 960 PPQ and integer frames at 48 000 Hz, half-open `[start, end)`. dB for gains (`10 ** (db / 20)`), MIDI note numbers and semitones for pitch.
* Style: typed public functions, a file docstring saying what the file is for, small single-purpose functions, comments that say why. No dead code, debug output or commented-out code. Do not edit files outside your list or any existing test file; add extra tests only in a new `tests/music/test_<task>_extra.py`. Never weaken or skip a test; if one seems wrong, message the lead with `QUESTION:`.
* Run only your tests: `PYTHONPATH=tests/music:. /home/ychamel/Projects/MetaHarness-next/.dev/mh-home/tool-data/p_7vzkrw7lgpfd/tide-venv-root/venv/bin/python -m pytest tests/music/<file> -q` (shared venv with pytest, numpy, scipy, jsonschema; run from your worktree root, add `tests/music` to PYTHONPATH as shown). Commit on your branch with a message ending `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` and message the lead the hash, the tests run, and anything left open.
* Fixtures for the tests live in `tests/music/music_fixtures.py` (`base_score()` is the 12-bar, 96 BPM score the numbers below come from; `hand_music()` the matching compiled document).

## Instruments (`tide.music.instruments`)

* `render_note(instrument, *, midi, velocity, duration_frames, articulation, seed, read_source=None, rate=48000) -> (n, 2) float32` renders one note including its release tail; `n >= duration_frames`. `seed` is the note's integer seed (see common rules); the caller derives it.
* `validate_instrument(name, instrument, records)` raises `TideError` for a defect. Its `path` is the bare pointer `#/instruments/<name>/...` (for example `#/instruments/harp/settings/decay_s`); `validate_score` prefixes it with `score:<id>`. Also export `ARTICULATIONS = ("normal", "soft", "accent", "staccato", "legato")` for the validator.

Patch catalog. Unknown patch names, unknown setting names, wrong types or out-of-range values raise `INVALID_DOCUMENT` at `/instruments/<name>/patch` or `/instruments/<name>/settings/<setting>`. Every patch also accepts `pan` in [-1, 1] default 0 (equal-power).

| patch | settings (range, default) | character and gating |
| --- | --- | --- |
| `pluck` | `decay_s` 0.2-8 (1.6, T60), `brightness` 0-1 (0.5) | plucked-string additive partials with a short noise onset; **free ringing**, `duration_frames` ignored |
| `bronze` | `decay_s` 0.3-10 (3.5, T60), `strike` 0-1 (0.6), `inharmonic` 0.5-1.5 (1.0) | struck bell or gong: inharmonic partials (ratios about 1, 2.76, 5.40, 8.93, scaled by `inharmonic`), free ringing |
| `pad` | `attack_s` 0.01-4 (0.6), `release_s` 0.01-4 (1.2), `detune_cents` 0-50 (7), `brightness` 0-1 (0.4) | detuned soft stack, **gated**: sounds for `duration_frames`, then releases |
| `sub` | `attack_s` 0.002-1 (0.01), `release_s` 0.01-2 (0.15), `drive` 0-1 (0.2) | low sine with gentle saturation; fundamental dominant; gated |
| `sampler` | `attack_s` 0-2 (0.005), `release_s` 0.01-4 (0.3) | plays the whole native `source_id` pitched from `root_midi`; gated. Needs `source_id` (known in `records`, else `MISSING_SOURCE` at `/instruments/<name>/source_id`) and `root_midi` (else `INVALID_DOCUMENT` at `/instruments/<name>/root_midi`). Other patches must not carry `source_id` or `root_midi` (`INVALID_DOCUMENT`). |

Behavior:

* Velocity maps to amplitude monotonically: `velocity ** 1.5` (0 is silent). At velocity 1 one note peaks in (0.3, 0.9] and never exceeds 1.
* Articulations: `soft` velocity x0.7 and gated attack x2; `accent` velocity x1.25 capped at 1; `staccato` gated duration x0.5 and a free-ringing patch is damped by a 20 ms linear fade starting at duration/2; `legato` gated duration x1.1; `normal` unchanged.
* Tail: a free-ringing note renders `ceil(decay_s * 80 / 60 * rate)` frames from its onset (envelope below -80 dB by then). A gated note ends `release_s` after its gated end.
* Each patch makes its own stereo image (for example channel detune); no DC (|mean| below 1e-3); all output finite.
* **Sampler, native first.** `read_source(source_id)` returns `(native_rate, frames x channels)`. Mono is duplicated to stereo, stereo kept, more channels is `INVALID_DOCUMENT`. Pitch shift and rate conversion are ONE polyphase resample from the native rate: the output/input rate ratio is `Fraction(rate, native_rate) / 2 ** ((midi - root_midi) / 12)` approximated with `Fraction.limit_denominator(1000)` and applied with `scipy.signal.resample_poly(x, up, down, axis=0)`. The resampler's anti-alias filter removes anything that lands above the output Nyquist (a 30 kHz tone from a 96 kHz source shifted up vanishes instead of folding down); a 30 kHz tone shifted one octave down arrives at 15 kHz at full level. Never downsample to 48 kHz before pitching. Then apply attack, gate, release and velocity.
