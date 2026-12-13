# T1 · Clock, harmony and note expansion (standard worker)

**Goal.** Implement the one musical clock, the chord/pitch rules and the note expander of `tide.music`, so that later tasks (validate, compile, render, example) build on exact tick/frame math.

**Files you own (edit only these).** `tide/music/clock.py`, `tide/music/harmony.py`, `tide/music/notes.py`. Stubs with the exact signatures exist; keep them (add private helpers as needed).

**Acceptance tests (already written, must pass unchanged).** `tests/music/test_clock.py`, `tests/music/test_notes_harmony.py`.

**Depends on.** Nothing (use `tide.common` only). T4 and T5 consume your functions.

**Do not** reimplement beat/bar math elsewhere; T4 and T5 call `grid_ticks`, `tick_to_frame`, `chord_at`, `resolve_pitch`, `stem_notes`.

Done = both test files green, commit hash reported. Mention any ambiguity you resolved.
