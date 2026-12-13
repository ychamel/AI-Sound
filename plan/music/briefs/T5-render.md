# T5 · Stem rendering (mid worker)

**Goal.** `render_stem`: turn a stem's placed motifs and imported performances into one full-length, aligned 48 kHz stereo buffer, with correct loop-tail folding and section isolation.

**Files you own.** `tide/music/render.py`.

**Acceptance tests (must pass unchanged).** `tests/music/test_render.py`.

**Depends on.** T1 (`clock.tick_to_frame`, `notes.stem_notes`) and T2 (`instruments.render_note`), merged before you start. Reuse them; do not reimplement note expansion or patch DSP.

## Common rules (every music task)

* Package `tide.music` in `tide/music/`; the public surface is re-exported by `tide/music/__init__.py` (already written, do not edit). Imports allowed: `tide.common` (`TideError`, `digest`, `read_wav`, `write_wav`, `sha256_file`, constants `SAMPLE_RATE`, `PPQ`), NumPy, SciPy, stdlib, and other `tide.music` modules named in your brief. Never import `tide.core`, `tide.store`, `tide.ops` or anything with torch/inference deps. No import-time I/O or process-global state.
* Buffers: finite NumPy `(frames, 2)` float32 at 48 000 Hz. Native sources are `(rate, float32 frames x channels)` from `tide.common.read_wav`.
* Errors: raise `tide.common.TideError(code, path, message, hint)`. Use only the shared codes `INVALID_INPUT` (bad argument), `INVALID_DOCUMENT` (semantic score defect), `BAD_REFERENCE` (unknown id), `BAD_ROUTE` (unknown bus), `MISSING_SOURCE` (source absent or unusable). A score defect path is `score:<score id>#<json pointer>` (e.g. `score:causeway#/stems/score/parts/0/motif`); a hint says how to fix it.
* Determinism: same inputs give identical bytes. Never use `random`, the global NumPy RNG, `hash()`, time, paths or iteration order of sets as entropy. A note's random stream is `numpy.random.Generator(PCG64(int(digest([score_seed, stem_id, part_index, note_index])[:8], 16)))`; changing one note or stem never changes another.
* Units: integer ticks at 960 PPQ and integer frames at 48 000 Hz, half-open `[start, end)`. dB for gains (`10 ** (db / 20)`), MIDI note numbers and semitones for pitch.
* Style: typed public functions, a file docstring saying what the file is for, small single-purpose functions, comments that say why. No dead code, debug output or commented-out code. Do not edit files outside your list or any existing test file; add extra tests only in a new `tests/music/test_<task>_extra.py`. Never weaken or skip a test; if one seems wrong, message the lead with `QUESTION:`.
* Run only your tests: `PYTHONPATH=tests/music:. /home/ychamel/Projects/MetaHarness-next/.dev/mh-home/tool-data/p_7vzkrw7lgpfd/tide-venv-root/venv/bin/python -m pytest tests/music/<file> -q` (shared venv with pytest, numpy, scipy, jsonschema; run from your worktree root, add `tests/music` to PYTHONPATH as shown). Commit on your branch with a message ending `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` and message the lead the hash, the tests run, and anything left open.
* Fixtures for the tests live in `tests/music/music_fixtures.py` (`base_score()` is the 12-bar, 96 BPM score the numbers below come from; `hand_music()` the matching compiled document).

## Stem rendering (`tide.music.render.render_stem`)

`render_stem(score, stem_id, read_source) -> (tick_to_frame(length_ticks), 2) float32`, deterministic, `stem gain_db` NOT applied (bank carries it), no normalization, limiter or dither. Unknown stem: `BAD_REFERENCE`. `read_source(source_id)` errors (`TideError`) propagate unchanged.

* Notes come from `notes.stem_notes`; each is rendered by `instruments.render_note(instrument, midi=, velocity=, duration_frames=, articulation=, seed=, read_source=)` with the seed from the common rules (`score_seed, stem_id, part_index, note_index`), scaled by the placement `gain_db`, and added at `frame`.
* **Sections render in isolation.** The stem buffer is the concatenation of the section renders. A note's samples that pass its section's end are, in a **looping** section, added circularly back at the section start (the tail continues as the loop plays); in a **non-looping** section they are cut at the end with a linear fade over the last 480 frames of the section (gain `(end - 1 - i) / 479` for frame `i` in `[end - 480, end)`, applied to that note's contribution only). A tail never lands in the next section. A note whose tail is longer than the section folds repeatedly (modulo the section length).
* Frames before a new note's onset are bit-identical whether or not that note exists; stems share nothing: editing another stem, an unused instrument, motif, or `stem gain_db` leaves this stem's bytes unchanged.
* **Performances** (`stems[s].performances`): crop `[start_native, end_native)` of the native master, convert exactly to 48 kHz with one `resample_poly(up=48000/g, down=rate/g)` (`g = gcd`), mono duplicated to stereo, scale by `gain_db`, and add at `tick_to_frame(tick)`. Their length is `L = floor((end-start)*48000/rate + 1/2)` frames (ties up; exact for 96 kHz, rounded for 44.1 kHz and other awkward lengths): take the `resample_poly` output and trim or zero-pad it to `L`. They follow the section rule above.
* Performance budget: the three example stems (30 s each) render in well under 30 s total on this machine; vectorize partial synthesis and write each note into the buffer with slice adds.
