# NOTES (workstream S lead)

State: **WORKSTREAM_DONE**. S1-S6 merged on `mh/ejowyf4n/lead-sources`; orchestrator integration branch merged in.
Tests: `python -m pytest tests/sources -q` -> 84 passed, 1 skipped (the real GPU test; OPEN with a blocker record in `build/sources/real_generation.json`).
Gates: py-check lint, format and types clean on `tide/store`, `tide/worker`, `tests/sources`, `inference/`.
Test command: `$MH_TOOL_DATA/sources-venv/bin/python -m pytest tests/sources -q`.

Evidence
- AC3 OPEN: NVML 595.112 vs kernel module 595.99.02 (inside sandboxes: nvidia-smi exit 9). Rerun `TIDE_REAL_GPU=1 inference/evaluate/real_acceptance.sh --model <id>`.
- CPU OBSERVATION (not AC3): small-sfx-base, 2 s take, load 13.2 s, inference 50 s, ingested and reopened (docs/models.md).
- Search P@3/MRR and CLAP verdict (not adopted) in docs/sources.md and docs/models.md.

Follow-ups for others: C uses `store.lineage` for `bank.sources` ancestors; T may expose `search(like=)` and the probe extras `service`, `gpu`, `next_action`; `.pylib` stays untracked; rerun `inference/setup.sh` from the integrated checkout so the editable `tide` path is valid after worker worktrees are removed.
