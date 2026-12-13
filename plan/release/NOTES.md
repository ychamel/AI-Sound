# R lead notes (keep current)
Branch mh/ejowyf4n/lead-release @ 7de1324: release library complete (closure, projection, export, provenance, clearance, verify) + scripts/evidence (ac6, engine, exports, hashes). `uv run --no-sync python -m pytest tests/release tests/integration -q` → 105 passed.
In flight: rel-t6-runner (scripts/integrate.py), rel-t8-rights-cases (examples/rights).
Next: T7 report/curate/docs after T6; W4 real end-to-end after upstream (C bank, T CLI, G engine.json) merges into the integration branch; ask G for launch command.
Env: use `uv run --no-sync python -m pytest ...`; no `.venv/bin/python`, no `2>&1 | tail` pipes with it.

Update: merged integration branch (core build) into lead-release. Real core banks cue:gate_chime, event:footstep, event:gate_unlock export + verify cleanly for game and pack (6/6 assets). Scene needs music/sources merges. T6 runner merged (b2e8e6b); T7 (rel-t7-report) in flight; T1..T6,T8,T10 workers dismissed.

## Status (final-run stage)
All R tasks merged: T1-T6, T8, T10, T7 (report/curate/docs). T9 = tests/integration/test_end_to_end.py (marker `integration`, registered in tests/integration/conftest.py).
Real run on merged tools+godot+music+core: health, validate, build_cue/family/scene, audition (AC6 16/16), export_game/pack, check, rights_demo (22/22), parity, worker_offline, godot (engine 10/10, `GODOT` env or PATH `godot`), music (AC4 replay script, 12 checks) all verified. OPEN: gpu (worker not running; NVML mismatch on this host). Evidence: build/evidence/evidence.json; docs/report.md; deliverables/ (about 107 MB, size warning only, per ARC-010).
Fixes made against real shapes: comparison.json `gain_observations` breakpoints + peak_dbfs/wet_tails (ac6), play rows may be dropped with empty take_id (engine), game export that drops assets is refused by verify (incomplete_scenes) = designed outcome in rights_demo, hermetic project copy without .tide cache per run (parity cold cache), godot --import first.
REL-016: report observed column is a compact fact summary; full detail lives in evidence.json.
Run: `GODOT=<godot> uv run --no-sync python scripts/integrate.py --project examples/tide_gate --out build/evidence` then scripts/report.py and scripts/curate.py (see docs/release.md).
