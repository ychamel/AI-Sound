# Workstream R · Release and evidence — tasks (decision prefix REL-)

Owned paths: `tide/release/`, `tests/release/`, `tests/integration/`, `examples/rights/`, `docs/release.md`, `docs/report.md`, `scripts/`, `deliverables/`.
Dev env in a worktree: `git merge 2c88107` (COR skeleton) then `uv venv .venv && uv pip install -e '.[test]'`; run `.venv/bin/python -m pytest tests/release -q`.

## Architecture (library)
```
bankio.py      only module that reads/writes bank trees (read_bank, read_traces, verify_audio_files, write_json)   [lead, done]
closure.py     pure: decide_assets(bank, use) -> {asset_id: AssetDecision}                                         T1
projection.py  pure: project(bank, traces, decisions, use) -> Projection                                            T2
export.py      export_bank: bankio -> closure -> projection -> fresh tree, rights.json last                         T3
provenance.py  per-asset provenance.json document (pure builder)                                                    T3
verify.py      verify_export: independent re-check of the exported tree                                             T4
```
Stubs with full docstrings and acceptance tests (`tests/release/test_{closure,export,verify}.py`, fixtures `bankfx.py`) are written by the lead and fail against the stubs. Workers make them pass without editing them (extra tests go in new files).

## Tasks
| ID | Scope (exclusive files) | Depends | Tier | Done when |
| --- | --- | --- | --- | --- |
| T1 | `tide/release/closure.py`, `tests/release/test_closure_more.py` | skeleton | mid | `tests/release/test_closure.py` passes |
| T2 | `tide/release/projection.py`, `tests/release/test_projection.py` | skeleton | mid | projection unit tests (own) pass; semantics per stub docstring incl. ARC-010 live-only rule |
| T3 | `tide/release/export.py`, `tide/release/provenance.py`, `tests/release/test_provenance.py` | T1,T2 | standard | `test_export.py` passes |
| T4 | `tide/release/verify.py`, `tests/release/test_verify_more.py` | T3 | standard | `test_verify.py` passes |
| T5 | `scripts/evidence/{__init__,ac6,exports,hashes}.py`, `tests/integration/test_evidence_units.py` | skeleton | standard | independent proofs run on synthetic review/bank fixtures: AC6 numeric proof, game/pack rights demo on a real or fixture bank, shipped-hash verifier |
| T6 | `scripts/integrate.py`, `scripts/evidence/{steps,mcpclient}.py`, `tests/integration/test_runner.py`, `tests/integration/fake_tide.py` | T5 | mid | runner proven against a fake CLI: step statuses verified/failed/OPEN, evidence.json schema |
| T7 | `scripts/report.py`, `scripts/curate.py`, `docs/release.md`, `docs/report.md` skeleton, `deliverables/README.md`, `tests/integration/test_report.py` | T6 | standard | report + curated set generated from an evidence.json fixture; MANIFEST verified |
| T8 | `scripts/make_rights_cases.py`, `examples/rights/**`, `tests/release/test_rights_cases.py` | T3 | standard | each case exports as its `expected.json` says for both uses |
| T10 | `tide/release/clearance.py`, `tests/release/test_clearance_more.py` | T1 | standard | `test_clearance.py` passes; T7 uses it |
| T9 | `tests/integration/test_end_to_end.py` | upstream C,T,M,S merged | lead + mid | real run: health → cue/family/scene build → audition → exports → verify; Godot OPEN or verified |

Waves: **W1** T1,T2,T5 (parallel, disjoint). **W2** T3,T6. **W3** T4,T7,T8,T10 (T10 can start with W2). **W4** (after upstream merged into integration) T9 and the real evidence run, deliverables curation, final report.

## Gates
Each DONE: targeted tests green, `git diff --stat` inside scope, no edits to acceptance tests. Lead merges, reruns `tests/release` after each merge. Final: `tests/release`, `tests/integration` (OPEN items listed explicitly), `python scripts/integrate.py` on the integrated tip.

## Risks / open
- Upstream (C bank, T CLI, G launch/engine.json) not merged: T6/T9 rely on contracts only until W4.
- Godot launch command and engine.json path come from G's docs/godot.md (ask at W3). Missing Godot/engine → status OPEN, never silently skipped.
- GPU AC3 real generation stays OPEN; R only reports S's probe/evidence and proves "worker stopped" exports work (runner runs with no worker).
