# T5 · Stem rendering (mid worker)

**Goal.** `render_stem`: turn a stem's placed motifs and imported performances into one full-length, aligned 48 kHz stereo buffer, with correct loop-tail folding and section isolation.

**Files you own.** `tide/music/render.py`.

**Acceptance tests (must pass unchanged).** `tests/music/test_render.py`.

**Depends on.** T1 (`clock.tick_to_frame`, `notes.stem_notes`) and T2 (`instruments.render_note`), merged before you start. Reuse them; do not reimplement note expansion or patch DSP.
