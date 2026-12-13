# T2 · Instrument patches and the native-first sampler (mid worker)

**Goal.** Deterministic NumPy/SciPy patches that make the score sound like the Tide Gate: ancient, salt-worn stone, spare and resonant, not generic. The five patches below must be usable for a calm minor-mode motif (pluck, bronze), a drone (pad), a low pulse (sub) and a sample (sampler).

**Files you own.** `tide/music/instruments.py` (you may add private modules `tide/music/_dsp.py` if it keeps files readable; no other files).

**Acceptance tests (must pass unchanged).** `tests/music/test_instruments.py`.

**Depends on.** Nothing. T4 (validation) uses `validate_instrument` and `ARTICULATIONS`; T5 (render) uses `render_note`.

**Sound quality.** Judge by ear-proxies you can measure (spectra, envelopes) and keep notes short in your report: what makes each patch distinct. No clipping, no clicks at note start/end (envelopes begin and end at exactly 0), no DC. Cheap enough to render a 30 s, ~200-note stem in a few seconds: vectorize partials, no per-sample Python loops.
