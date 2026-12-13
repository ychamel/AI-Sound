# NOTES (workstream S lead)

State: planning complete, awaiting APPROVED. Branch `mh/ejowyf4n/lead-sources`; merged COR 2c88107.
Done: `docs/models.md` (research, verified), stubs for `tide/store`, `tide/worker`, `inference/tide_inference`, acceptance tests in `tests/sources/` (all fail against stubs except none; real test fails until probe exists).
Test command: `$MH_TOOL_DATA/sources-venv/bin/python -m pytest tests/sources -q` (venv: numpy scipy pytest jsonschema).
GPU: `nvidia-smi` fails (module 595.99.02 vs NVML 595.112). Real generation OPEN.
Next: on APPROVED spawn wave 1 (S1, S3, S4) in worktrees, merge, then wave 2.
