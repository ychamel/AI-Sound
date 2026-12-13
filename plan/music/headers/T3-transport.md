# T3 · Transport, scheduling and playback of decisions (mid worker)

**Goal.** The shared musical transport (the reference rule Godot mirrors): quantized level/section requests, supersede/cancel, pause/resume, seek; plus applying resolved decisions to stems (level gates, equal-power section crossfades, loop-wrapped positions).

**Files you own.** `tide/music/transport.py`, `tide/music/schedule.py`, `tide/music/playback.py`.

**Acceptance tests (must pass unchanged).** `tests/music/test_schedule.py`, `tests/music/test_transport.py`, `tests/music/test_playback.py`, `tests/music/test_vectors.py` (reads `tests/music/vectors/transition_vectors.json`, the shared Core/Godot parity vectors; their expected values are hand-derived from the rules - if you believe one is wrong, message the lead with the case name before changing anything).

**Depends on.** Nothing: the tests use a hand-written compiled `music` document (`hand_music()`); do not import `clock` or the compiler. `schedule` and `music_layers` are consumed by `tide.core` (Core owner) for the trace and the mixer; keep signatures exactly as in the stubs.

**Design hints.** Keep the transport a small pure state machine with one place for the boundary rule; `schedule` and `seek` are thin wrappers (replay of recorded requests). `playback` must be vectorized by segments (no per-frame Python loops), 960 000-frame inputs finish in well under a second.
