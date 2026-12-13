# Core NOTES (resume point)

State: wave 0 committed (2c88107, merged to integration). Plan written; PLAN_READY sent; waiting for orchestrator APPROVED.
Branch: mh/ejowyf4n/lead-core, worktree lead-core. Venv: .venv (uv, --system-site-packages, pytest).
Next: on APPROVED dispatch wave 1 (T1,T2,T4,T5) with worktree:true workers; merge, gate, then wave 2.
Decisions: plan/core/DECISIONS-COR.md. Internal interfaces: plan/core/INTERFACES.md.

## Update
APPROVED with ARC-007/008 corrections (applied, commit 8d1a45c). Wave 1 dispatched: core-t1-dsp, core-t2-validate, core-t4-trace, core-t5-mixer (worktrees).
Next: merge each reported hash (git merge <hash>), run `.venv/bin/python -m pytest tests/core -q`; then wave 2 (T3, T6).
Acceptance test tests/core/test_acceptance_scene.py still to write (lead) before wave 2 merges.

## Update 3
Merged: T1 (9523b77), T2 (c07ed5f), T3 (a2ad0c1), T4 (6690aa6), T5+T5b (9c12940), T6 (d814c2b), T7 (849e374), T8 (f68b313); public exports in tide/core/__init__.py; docs/authoring.md. 160 core tests pass, 5 acceptance tests SKIPPED (OPEN) until M ships examples/tide_gate/scores/causeway.json + sources and tide.store sidecars exist on integration.
Run tests: UV_CACHE_DIR=$MH_TOOL_DATA/uv UV_PROJECT_ENVIRONMENT=$MH_TOOL_DATA/tide-venv-root/venv PYTHONPATH=. uv run --no-sync python -m pytest tests/core -q
Remaining: (1) when M/S merged into integration: merge it, run tests/core/test_acceptance_scene.py, fix seams (stem key inputs, music_layers use, replay layer names, headroom), measure real mixes; (2) lint pass (ruff/mypy if available); (3) WORKSTREAM_DONE.

## Final
Integrated with real tide.music and tide.store (merged lead-music 2c798ca sidecar fix): 165 tests pass, 0 skipped incl. tests/core/test_acceptance_scene.py.
Proof numbers (build/proof.py on replay): duck gain 0/-5/-5/0 dB at frames 480000/481680/500640/534720; unequal_outside 0, unequal_inside 108732, max_outside_delta 0.0, first/last diff 480002/534704; layers score,pulse,ambience,steps,gate (crest silent); steps/gate/ambience identical A vs B; cold build 22 misses (18 cue, 3 stem, 1 trace), duck-only rebuild 0 misses.
