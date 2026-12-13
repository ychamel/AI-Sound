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
