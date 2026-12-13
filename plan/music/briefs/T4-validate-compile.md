# T4 · Score validation and compilation (standard worker)

**Goal.** Semantic validation of a score document with actionable errors, and compilation to the bank `Music` document.

**Files you own.** `tide/music/validate.py`, `tide/music/compile.py`.

**Acceptance tests (must pass unchanged).** `tests/music/test_validate.py`, `tests/music/test_compile.py`.

**Depends on.** T1 (`clock`, `harmony`, `notes` - merged before you start) and T2 (`instruments.validate_instrument`, `ARTICULATIONS`; merged before you start). Do not duplicate their logic. Schema validity is checked by the caller (`tide.schemas.documents.schema_errors`); you check what the schema cannot.

## Common rules (every music task)

* Package `tide.music` in `tide/music/`; the public surface is re-exported by `tide/music/__init__.py` (already written, do not edit). Imports allowed: `tide.common` (`TideError`, `digest`, `read_wav`, `write_wav`, `sha256_file`, constants `SAMPLE_RATE`, `PPQ`), NumPy, SciPy, stdlib, and other `tide.music` modules named in your brief. Never import `tide.core`, `tide.store`, `tide.ops` or anything with torch/inference deps. No import-time I/O or process-global state.
* Buffers: finite NumPy `(frames, 2)` float32 at 48 000 Hz. Native sources are `(rate, float32 frames x channels)` from `tide.common.read_wav`.
* Errors: raise `tide.common.TideError(code, path, message, hint)`. Use only the shared codes `INVALID_INPUT` (bad argument), `INVALID_DOCUMENT` (semantic score defect), `BAD_REFERENCE` (unknown id), `BAD_ROUTE` (unknown bus), `MISSING_SOURCE` (source absent or unusable). A score defect path is `score:<score id>#<json pointer>` (e.g. `score:causeway#/stems/score/parts/0/motif`); a hint says how to fix it.
* Determinism: same inputs give identical bytes. Never use `random`, the global NumPy RNG, `hash()`, time, paths or iteration order of sets as entropy. A note's random stream is `numpy.random.Generator(PCG64(int(digest([score_seed, stem_id, part_index, note_index])[:8], 16)))`; changing one note or stem never changes another.
* Units: integer ticks at 960 PPQ and integer frames at 48 000 Hz, half-open `[start, end)`. dB for gains (`10 ** (db / 20)`), MIDI note numbers and semitones for pitch.
* Style: typed public functions, a file docstring saying what the file is for, small single-purpose functions, comments that say why. No dead code, debug output or commented-out code. Do not edit files outside your list or any existing test file; add extra tests only in a new `tests/music/test_<task>_extra.py`. Never weaken or skip a test; if one seems wrong, message the lead with `QUESTION:`.
* Run only your tests: `PYTHONPATH=tests/music:. /home/ychamel/Projects/MetaHarness-next/.dev/mh-home/tool-data/p_7vzkrw7lgpfd/tide-venv-root/venv/bin/python -m pytest tests/music/<file> -q` (shared venv with pytest, numpy, scipy, jsonschema; run from your worktree root, add `tests/music` to PYTHONPATH as shown). Commit on your branch with a message ending `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` and message the lead the hash, the tests run, and anything left open.
* Fixtures for the tests live in `tests/music/music_fixtures.py` (`base_score()` is the 12-bar, 96 BPM score the numbers below come from; `hand_music()` the matching compiled document).

## Validation and compilation (`tide.music.validate`, `tide.music.compile`)

`validate_score(score, *, records, buses, events)` assumes the document already passed the JSON Schema. It raises `TideError` for the FIRST defect in this order, path `score:<score id>#<pointer>`, with a `message` stating the observed value and a `hint` stating the fix:

1. `/meter` denominator not a power of two giving whole ticks per beat (`INVALID_DOCUMENT`, via `clock.beat_ticks`).
2. `/tempo/<i>/tick` first entry not 0 or not strictly increasing. `/harmony/<i>/tick` the same.
3. `/length_ticks` not a whole number of bars.
4. Sections (`INVALID_DOCUMENT`): ids unique (`/sections/<i>/id`); each `start_tick` and `end_tick` on a bar (`/sections/<i>/end_tick`...) checked for all sections before contiguity; then `sections[0].start_tick == 0`, `start_tick[i] == end_tick[i-1]` (`/sections/<i>/start_tick`), last `end_tick == length_ticks` (`/sections/<i>/end_tick`), `start < end`.
5. Instruments: each via `validate_instrument` (prefix the pointer with `score:<id>`). A sampler `source_id` must be a key of `records` (`MISSING_SOURCE`).
6. Motifs: every note articulation in `ARTICULATIONS` (`/motifs/<m>/notes/<n>/articulation`); `tick + duration_ticks <= motif.ticks` (`/motifs/<m>/notes/<n>/duration_ticks`).
7. Stems in document order: bus in `buses` (`BAD_ROUTE`, `/stems/<s>/bus`); at least one stem has `min_level == 0` (error at `/stems`); parts: motif and instrument exist (`BAD_REFERENCE`, `/stems/<s>/parts/<i>/motif` or `/instrument`); every note (via `stem_notes`) lies inside one section: its start section is not `None` and its end tick `<=` that section's end, and `<= length_ticks`; resolved MIDI in 0..127 - all violations reported at `/stems/<s>/parts/<i>` (message names the offending note index, tick and pitch). Performances: `source_id` in `records` (`MISSING_SOURCE`, `.../performances/<i>/source_id`); `0 <= start_native < end_native <= record.frames` (`.../end_native`); NO divisibility rule - any native length is valid, its delivered length is `floor((end_native - start_native) * 48000 / sample_rate + 1/2)` frames (ARC-012); the placed frames fit: `tick_to_frame(tick) + frames <= tick_to_frame(length_ticks)` and the end falls inside the section containing `tick` (`.../tick`). A record with more than 2 channels is `INVALID_DOCUMENT` at `.../source_id`.
8. Transitions: `from` and `to` are section ids (`BAD_REFERENCE`, `/transitions/<i>/from` or `/to`), `from != to` and the `(from, to)` pair unique (`INVALID_DOCUMENT`, `/transitions/<i>`), `stinger_event_id` in `events` (`BAD_REFERENCE`, `/transitions/<i>/stinger_event_id`).

`compile_score(score)` is pure and returns the bank `Music` document WITHOUT stem asset ids: `{id, frames, ppq: 960, meter, tempo: [{tick, bpm, frame}], beats, bars, sections: [{id, start_frame, end_frame, loop}], transitions (each `{from, to, quantize, fade_frames}` plus `stinger_event_id` only when authored), level_quantize, fade_frames, stems: {stem_id: {bus, gain_db, min_level}}}` - plain Python ints/floats/strings/bools (JSON-serializable, no NumPy scalars), `frames = tick_to_frame(length_ticks)`, `beats`/`bars` from `grid_ticks` through `tick_to_frame` (end boundary included). It does not mutate its input.
