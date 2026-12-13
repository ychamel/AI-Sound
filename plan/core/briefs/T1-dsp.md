# T1 DSP and cue rendering (tiered-worker-v2)
Read first: /home/ychamel/Projects/MetaHarness-next/.dev/mh-home/goals/t_ejowyf4n3nvr/shared/design/WORKER-RULES.md, plan/core/INTERFACES.md and plan/core/DECISIONS-COR.md (your worktree). Python: `.venv/bin/python -m pytest tests/core/<your file> -q` (merge/copy nothing from other tasks; use fakes in your own tests). Edit ONLY the files listed under Scope. Commit on your branch and message the lead the commit hash. Tests first: write failing tests, then implement. Type annotations, file docstrings, no dead code.

Scope: tide/core/dsp.py, tide/core/cue_render.py, tests/core/test_dsp.py, tests/core/test_cue_render.py.
Contract: authoring schema cue/layer in shared/design/interfaces/authoring.v1.schema.json and "Semantics beyond schema" in authoring.v1.md.

Implement `render_cue(cue: Doc, read_source: Callable[[str], Native]) -> Audio` (float32, shape (cue["frames"],2), deterministic).
Layers (offset_frame, frames, gain_db, attack_frames, release_frames, optional pan, pitch_st, lowpass_hz, decay_frames):
* osc: sine/square/triangle/saw at hz (pitch_st shifts hz by 2**(st/12)); end_hz glides linearly over the layer (integrate phase). Band-limit square/saw (PolyBLEP or additive up to 24 kHz; no aliasing above Nyquist - assert in test that energy above 20 kHz is <-60 dB of peak for a 3 kHz saw).
* noise: white/pink/brown from seeded PCG64 (COR-003 seed function `layer_seed(cue_seed, cue_id, index)`; pink via FFT shaping or filter, brown integrated white with leak, each normalized to unit RMS before gain).
* source: read_source(source_id) -> (rate, frames x channels); crop [start_native,end_native) in native frames FIRST, apply pitch_st by resampling in the native domain (combined with the rate conversion to 48000 in one resample_poly using a rational approximation of 48000/rate*2**(-st/12), limit_denominator <= 4000), downmix/upmix to stereo, then trim/pad to layer frames. Reject bad intervals (TideError BAD_REFERENCE with path "cue:<id>#/layers/<i>/end_native").
* envelope: linear attack, exponential decay (decay_frames = time constant to -60 dB... define: gain 10**(-3*t/decay_frames)), linear release over the final release_frames of the layer; lowpass_hz = 2nd-order Butterworth sosfilt; pan = constant power (INTERFACES.md).
* Layers sum at offset_frame in float64; frames past cue frames are cropped; result float32. No normalization, limiter or dither. Reject effective oscillator frequency >= 24000 with TideError BAD_REFERENCE... use code INVALID_DOCUMENT and the JSON pointer.
* `make_loopable(audio, loop, fade_frames=2400)` per COR-012 applied by render_cue when cue has "loop"; raise BAD_LOOP (path "cue:<id>#/loop") if end>frames, start>=end, or start < fade length.
Acceptance tests: determinism (two renders bit-equal); different cue ids/seeds differ; changing layer 1 does not change layer 0's noise (compare renders of cue with/without second layer, first layer frames equal); source layer pitch: a native 96 kHz 1 kHz sine pitched +12 st gives 2 kHz within 0.5 %; native 96 kHz source keeps content above 24 kHz? (no: just assert it was cropped and resampled from the native, not from a pre-resampled copy: a 40 kHz tone in a 96 kHz file pitched -12 st appears at 20 kHz); envelope exactness (attack ramp values at frame indexes); loop seam: for a noise bed with loop, |x[end-1]-x[start-1]| and next-sample step are within 3x the median sample-to-sample step; BAD_LOOP cases; no NaN; peak <= expected analytic bound.
Done = tests pass, ruff-free readable code, commit hash.

## AMENDMENTS (ARC-007 binding, override text above)
* Loop start 0 is valid; no 2400 minimum. make_loopable fade = min(2400, loop_start, (end-start)//4); fade 0 = no treatment. BAD_LOOP only for end>frames or start>=end.
* Reject (INVALID_DOCUMENT with pointer) layers whose offset_frame+frames exceeds the cue frames (placement must fit the cue), instead of cropping.
