# T10 clearance (standard worker)
Read first: plan/release/briefs/CONTRACT-EXCERPT.md, shared/design/WORKER-RULES.md, tide/release/clearance.py (stub with docstrings), tests/release/test_clearance.py (acceptance tests, do not edit).
Scope: tide/release/clearance.py, tests/release/test_clearance_more.py. Depends on T1 (closure.decide_assets).
Goal: implement contributing_assets and pack_clearance per the docstrings. A scene render depends on: every asset_id in trace plays (any status with asset_id), every stem asset of the trace/bank music score, assets of the score's transition stinger events and of events named by trace decisions' stinger_event_id. An event target covers its take, start and release cues. Reasons: f"{asset_id}: {Reason.text()}" for each blocking asset from decide_assets(bank, "pack"), sorted. Extra tests: stinger assets block a scene, derived-from-unknown asset blocks, empty-score scene, unknown scene id (BAD_REFERENCE with path "target").
Targeted checks: .venv/bin/python -m pytest tests/release/test_clearance.py tests/release/test_clearance_more.py -q.
Commit on your branch, message the lead the hash with commands and results.
