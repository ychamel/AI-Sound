# T3 · Transport, scheduling and playback of decisions (mid worker)

**Goal.** The shared musical transport (the reference rule Godot mirrors): quantized level/section requests, supersede/cancel, pause/resume, seek; plus applying resolved decisions to stems (level gates, equal-power section crossfades, loop-wrapped positions).

**Files you own.** `tide/music/transport.py`, `tide/music/schedule.py`, `tide/music/playback.py`.

**Acceptance tests (must pass unchanged).** `tests/music/test_schedule.py`, `tests/music/test_transport.py`, `tests/music/test_playback.py`.

**Depends on.** Nothing: the tests use a hand-written compiled `music` document (`hand_music()`); do not import `clock` or the compiler. `schedule` and `music_layers` are consumed by `tide.core` (Core owner) for the trace and the mixer; keep signatures exactly as in the stubs.

**Design hints.** Keep the transport a small pure state machine with one place for the boundary rule; `schedule` and `seek` are thin wrappers (replay of recorded requests). `playback` must be vectorized by segments (no per-frame Python loops), 960 000-frame inputs finish in well under a second.

## Common rules (every music task)

* Package `tide.music` in `tide/music/`; the public surface is re-exported by `tide/music/__init__.py` (already written, do not edit). Imports allowed: `tide.common` (`TideError`, `digest`, `read_wav`, `write_wav`, `sha256_file`, constants `SAMPLE_RATE`, `PPQ`), NumPy, SciPy, stdlib, and other `tide.music` modules named in your brief. Never import `tide.core`, `tide.store`, `tide.ops` or anything with torch/inference deps. No import-time I/O or process-global state.
* Buffers: finite NumPy `(frames, 2)` float32 at 48 000 Hz. Native sources are `(rate, float32 frames x channels)` from `tide.common.read_wav`.
* Errors: raise `tide.common.TideError(code, path, message, hint)`. Use only the shared codes `INVALID_INPUT` (bad argument), `INVALID_DOCUMENT` (semantic score defect), `BAD_REFERENCE` (unknown id), `BAD_ROUTE` (unknown bus), `MISSING_SOURCE` (source absent or unusable). A score defect path is `score:<score id>#<json pointer>` (e.g. `score:causeway#/stems/score/parts/0/motif`); a hint says how to fix it.
* Determinism: same inputs give identical bytes. Never use `random`, the global NumPy RNG, `hash()`, time, paths or iteration order of sets as entropy. A note's random stream is `numpy.random.Generator(PCG64(int(digest([score_seed, stem_id, part_index, note_index])[:8], 16)))`; changing one note or stem never changes another.
* Units: integer ticks at 960 PPQ and integer frames at 48 000 Hz, half-open `[start, end)`. dB for gains (`10 ** (db / 20)`), MIDI note numbers and semitones for pitch.
* Style: typed public functions, a file docstring saying what the file is for, small single-purpose functions, comments that say why. No dead code, debug output or commented-out code. Do not edit files outside your list or any existing test file; add extra tests only in a new `tests/music/test_<task>_extra.py`. Never weaken or skip a test; if one seems wrong, message the lead with `QUESTION:`.
* Run only your tests: `PYTHONPATH=tests/music:. /home/ychamel/Projects/MetaHarness-next/.dev/mh-home/tool-data/p_7vzkrw7lgpfd/tide-venv-root/venv/bin/python -m pytest tests/music/<file> -q` (shared venv with pytest, numpy, scipy, jsonschema; run from your worktree root, add `tests/music` to PYTHONPATH as shown). Commit on your branch with a message ending `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` and message the lead the hash, the tests run, and anything left open.
* Fixtures for the tests live in `tests/music/music_fixtures.py` (`base_score()` is the 12-bar, 96 BPM score the numbers below come from; `hand_music()` the matching compiled document).

## Transport and scheduling (`tide.music.transport`, `tide.music.schedule`)

Contract text from trace.v1 (normative): *Quantize a request to the first eligible beat or bar at or after its current score position. An exact boundary applies immediately unless already processed. A late request targets the next boundary, never backdates. For a looping section, include its end as a boundary and wrap to its start. Apply pending work due at a frame before subsequent input at that frame. Keep one pending request each for level and section. A new target supersedes pending work, requesting the current value or cancelling clears it. A same-frame section change starts at the destination start and retains the current level. Recalculate still-future boundaries in the new section. Fade gains from their current values, preserve allowed releases, and silence discontinued stems after the fade. No level change may restart the common performance. Immediate cues bypass quantization. Transport pause freezes state and frame, including pending work. Seek restores deterministic state by replaying history to the requested frame.*

Input documents (hand-built examples in `tests/music/music_fixtures.py`): `music` is the compiled score (`frames`, `beats`, `bars` in frames including 0 and the end, `sections: [{id,start_frame,end_frame,loop}]`, `transitions: [{from,to,quantize,fade_frames,stinger_event_id?}]`, `level_quantize`, `fade_frames`, `stems`). `initial` is `{score_id, section, level}`.

**State.** Transport frame `f` (integer, never restarts). Current section `S` with `[s, e)`, entered at transport frame `t0` at score position `s`. Score position at `f`: looping section `s + ((f - t0) mod (e - s))`; non-looping `min(s + (f - t0), e)` (it holds at its end). Level is an integer 0..2.

**Boundaries.** Candidate boundaries are the entries of `bars` (quantize `bar`) or `beats` (quantize `beat`, which include every bar) that lie in `[pos, e]` of the current section, ascending; `e` itself is always a candidate (sections end on bars) and for a looping section it is the wrap. Quantize `now` means the request frame. The transport frame of a boundary `b` is `f + (b - pos)`. The first candidate `>= pos` is chosen, unless that boundary is *spent*: a boundary is spent for the frame in which a decision has already been applied at it (the section entry boundary counts), so later same-frame requests and recalculations choose the first candidate `> pos`. If a non-looping section has no remaining candidate the request stays pending.

**Requests** (all take effect at the current frame, after pending work due at that frame was applied):
* Level `v` (0..2, else `INVALID_INPUT`) quantized by `music.level_quantize`, fade `music.fade_frames`. If `v` equals the applied level: clear a pending level (it becomes `cancelled`, `resolved_frame` = the request frame) and add no row; with nothing pending ignore the request. If `v` equals the pending target ignore it. Otherwise cancel any pending level and add a new pending row.
* Section `x` (unknown id: `BAD_REFERENCE`, message names the id). Same rules against the current section. Quantize, `fade_frames` and `stinger_event_id` come from the transition `(current section, x)`; with no such transition use quantize `bar`, `music.fade_frames` and no stinger.
* Cancel `target` (`level` or `section`): a pending request becomes `cancelled`; otherwise ignored.
* When a pending request becomes due (transport frame equals `due_frame`) it is applied: `status: applied`, `resolved_frame = due_frame`. Several due at one frame apply in request order. Applying a section sets `S = x`, `t0 = frame`, position `= start`; the level is kept; a pending level is recomputed in the new section (first candidate strictly after the entry boundary) and its row's `due_frame` updated. A pending section request is untouched by a level change.
* `request` with quantize `now` applies at once.

**Decision rows** (trace.v1) in request order: `{kind, request_frame, due_frame, value, status, resolved_frame?, fade_frames, stinger_event_id?}`. `status` is `applied`, `cancelled` (`resolved_frame` = the cancelling frame; `due_frame` stays what it was when cancelled) or `pending` (no `resolved_frame`). Keys with no value are absent. At the end of `schedule(..., frames)` anything due at or after `frames` stays `pending`.

**Pause and seek.** `MusicTransport.advance(n)` consumes `n` wall-clock frames; while paused the transport frame and all pending work stand still (due frames are transport frames), so the decisions after pause/resume equal an unpaused run. `pause()`/`resume()` take effect for subsequent `advance`. `seek(frame)` rebuilds state by replaying the recorded requests with `request_frame <= frame` (cancels likewise), drops later history, keeps the paused flag, and leaves the transport at `frame`. `state()` returns `{frame, section, level, score_frame, pending: [decision rows]}`; `decisions()` all rows.

**schedule(music, initial, actions, frames)**: run `level`, `section` and `cancel` actions in the given order (others ignored; frames within `[0, frames)` assumed ordered by frame, ties stay in input order) through a `MusicTransport`, advance to `frames - 1` boundary semantics: decisions due at frames `< frames` are applied, later ones stay pending. Pure: inputs are not mutated; same input, same output.

## Playback of decisions (`tide.music.playback`)

Inputs: the compiled `music`, `stems` = `{stem_id: (music.frames, 2) float32}` (a missing stem or a wrong length raises `INVALID_INPUT` naming the stem), `initial`, the decision rows from `schedule` and the output length `frames`. Only `applied` rows count, applied at `resolved_frame` (rows with `resolved_frame >= frames` do nothing).

* `state_at(music, initial, decisions, frame) -> {section, level, score_frame}`: the section and level after every applied row with `resolved_frame <= frame`, and the loop-wrapped score position (same rule as the transport).
* `music_layers(...) -> {stem_id: (frames, 2) float32}` on the transport timeline, `stem gain_db` NOT applied (the mixer applies static gains):
  * Position: a section row starts a *voice* at `resolved_frame` reading `stem[pos]`, `pos = start + ((t - t0) mod length)` (loop) or clamped (non-loop). The initial voice starts at frame 0 in `initial.section`.
  * Section crossfade: on a section row with `fade_frames = n > 0` every active voice keeps playing (loop wrap included) for `n` frames with its gain multiplied by `cos(pi/2 * u)`, the new voice rising with `sin(pi/2 * u)`, `u = (t - F) / n`; at `t >= F + n` old voices are dropped exactly. `n == 0` is a hard switch. A second section row during a fade multiplies the still-active voices' current gain into its own outgoing ramp.
  * Level gate: per stem the target is 1 when `level >= min_level` else 0. A level row at `F` with `n` fade frames ramps linearly in amplitude from the stem's current gate value (not from 0 or 1) to the target over `n` frames; a later row restarts from the current value; `n == 0` switches instantly; after the ramp the gate is exactly 0.0 or 1.0 so a closed stem is exactly silent and an open one is sample-identical to the stem buffer. The gate starts at the target of `initial.level` (no fade).
  * Layer = `gate(t) * sum(voice_gain(t) * stem[voice position(t)])`. Computing in float64 and casting to float32 at the end is fine; do not allocate per-frame Python loops (vectorize by segments).
* The common performance never restarts: with no section row, the level-1 stem and the base stem read the same positions at the same frames.
