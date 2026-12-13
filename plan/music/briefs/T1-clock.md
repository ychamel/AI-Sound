# T1 · Clock, harmony and note expansion (standard worker)

**Goal.** Implement the one musical clock, the chord/pitch rules and the note expander of `tide.music`, so that later tasks (validate, compile, render, example) build on exact tick/frame math.

**Files you own (edit only these).** `tide/music/clock.py`, `tide/music/harmony.py`, `tide/music/notes.py`. Stubs with the exact signatures exist; keep them (add private helpers as needed).

**Acceptance tests (already written, must pass unchanged).** `tests/music/test_clock.py`, `tests/music/test_notes_harmony.py`.

**Depends on.** Nothing (use `tide.common` only). T4 and T5 consume your functions.

**Do not** reimplement beat/bar math elsewhere; T4 and T5 call `grid_ticks`, `tick_to_frame`, `chord_at`, `resolve_pitch`, `stem_notes`.

Done = both test files green, commit hash reported. Mention any ambiguity you resolved.

## Common rules (every music task)

* Package `tide.music` in `tide/music/`; the public surface is re-exported by `tide/music/__init__.py` (already written, do not edit). Imports allowed: `tide.common` (`TideError`, `digest`, `read_wav`, `write_wav`, `sha256_file`, constants `SAMPLE_RATE`, `PPQ`), NumPy, SciPy, stdlib, and other `tide.music` modules named in your brief. Never import `tide.core`, `tide.store`, `tide.ops` or anything with torch/inference deps. No import-time I/O or process-global state.
* Buffers: finite NumPy `(frames, 2)` float32 at 48 000 Hz. Native sources are `(rate, float32 frames x channels)` from `tide.common.read_wav`.
* Errors: raise `tide.common.TideError(code, path, message, hint)`. Use only the shared codes `INVALID_INPUT` (bad argument), `INVALID_DOCUMENT` (semantic score defect), `BAD_REFERENCE` (unknown id), `BAD_ROUTE` (unknown bus), `MISSING_SOURCE` (source absent or unusable). A score defect path is `score:<score id>#<json pointer>` (e.g. `score:causeway#/stems/score/parts/0/motif`); a hint says how to fix it.
* Determinism: same inputs give identical bytes. Never use `random`, the global NumPy RNG, `hash()`, time, paths or iteration order of sets as entropy. A note's random stream is `numpy.random.Generator(PCG64(int(digest([score_seed, stem_id, part_index, note_index])[:8], 16)))`; changing one note or stem never changes another.
* Units: integer ticks at 960 PPQ and integer frames at 48 000 Hz, half-open `[start, end)`. dB for gains (`10 ** (db / 20)`), MIDI note numbers and semitones for pitch.
* Style: typed public functions, a file docstring saying what the file is for, small single-purpose functions, comments that say why. No dead code, debug output or commented-out code. Do not edit files outside your list or any existing test file; add extra tests only in a new `tests/music/test_<task>_extra.py`. Never weaken or skip a test; if one seems wrong, message the lead with `QUESTION:`.
* Run only your tests: `PYTHONPATH=tests/music:. /home/ychamel/Projects/MetaHarness-next/.dev/mh-home/tool-data/p_7vzkrw7lgpfd/tide-venv-root/venv/bin/python -m pytest tests/music/<file> -q` (shared venv with pytest, numpy, scipy, jsonschema; run from your worktree root, add `tests/music` to PYTHONPATH as shown). Commit on your branch with a message ending `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` and message the lead the hash, the tests run, and anything left open.
* Fixtures for the tests live in `tests/music/music_fixtures.py` (`base_score()` is the 12-bar, 96 BPM score the numbers below come from; `hand_music()` the matching compiled document).

## Clock, harmony, notes

**Tick to frame** (`tide.music.clock`). Convert ticks by integrating the ordered tempo segments from tick zero with the exact rational `Fraction(str(bpm))`. Sum the unrounded frame durations `ticks * rate * 60 / (960 * bpm)` of every segment and round the absolute position to the nearest frame, ties up (`floor(x + 1/2)`). Never add rounded durations. `rate` defaults to 48000; other rates exist only for baking native sources. A tick that is not a non-negative `int` (bool excluded) raises `INVALID_INPUT`.

* `beat_ticks(score)` = `960 * 4 // denominator`; `bar_ticks(score)` = `meter[0] * beat_ticks`. A denominator that is not a power of two (or does not divide 3840 exactly) raises `INVALID_DOCUMENT` at `score:<id>#/meter`.
* `grid_ticks(score, "beat"|"bar")`: every boundary tick from 0 through `length_ticks` inclusive (the end counts when it lies on the grid).

**Harmony** (`tide.music.harmony`). `chord_at(score, tick)`: the last `harmony` entry whose `tick <= tick`. `resolve_pitch(chord, degree, transpose_st=0)`: with `n = len(intervals)`, `root_midi + intervals[degree % n] + 12 * (degree // n) + transpose_st` (Python floor semantics, so negative degrees wrap down). Examples on `{root 50, [0,3,7,10]}`: degree 0→50, 3→60, 4→62, 5→65, 8→74, -1→48, -4→38, -5→36.

**Notes** (`tide.music.notes.stem_notes(score, stem_id)`). Expand every `stems[stem_id].parts[i]` (a placement of `motif` at `tick` on `instrument`, with optional `transpose_st` and `gain_db`) into note dicts, sorted by `(frame, part_index, note_index)`: `{frame, tick, duration_frames, midi, velocity, articulation, instrument, section, gain_db, part_index, note_index}`. `tick = placement.tick + note.tick`; the pitch is resolved against `chord_at(score, tick)` of the note's own absolute tick, plus the placement transpose; `frame = tick_to_frame(tick)`; `duration_frames = tick_to_frame(tick + duration_ticks) - frame` (nominal, articulation not applied); `section` is the id of the section that contains the note's start tick; `gain_db` is the placement's (default 0). Unknown stem raises `BAD_REFERENCE`. `stem_notes` never rejects pitch or section crossings (validation does); a note outside every section gets `section: None`.
