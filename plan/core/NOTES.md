# Core NOTES (resume point)

State: wave 0 committed (2c88107, merged to integration). Plan written; PLAN_READY sent; waiting for orchestrator APPROVED.
Branch: mh/ejowyf4n/lead-core, worktree lead-core. Venv: .venv (uv, --system-site-packages, pytest).
Next: on APPROVED dispatch wave 1 (T1,T2,T4,T5) with worktree:true workers; merge, gate, then wave 2.
Decisions: plan/core/DECISIONS-COR.md. Internal interfaces: plan/core/INTERFACES.md.

## Update
APPROVED with ARC-007/008 corrections (applied, commit 8d1a45c). Wave 1 dispatched: core-t1-dsp, core-t2-validate, core-t4-trace, core-t5-mixer (worktrees).
Next: merge each reported hash (git merge <hash>), run `.venv/bin/python -m pytest tests/core -q`; then wave 2 (T3, T6).
Acceptance test tests/core/test_acceptance_scene.py still to write (lead) before wave 2 merges.
