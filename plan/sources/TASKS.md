# Workstream S plan: sources and inference

Owned: `tide/store/`, `tide/worker/`, `inference/`, `tests/sources/`, `docs/sources.md`, `docs/models.md`.
Stubs, acceptance tests and the model evaluation (`docs/models.md`) exist on the branch before any worker starts.
Decisions: [DECISIONS.md](DECISIONS.md). Context for every brief: [briefs/COMMON.md](briefs/COMMON.md).

## Interfaces
Provided (python.v1, unchanged): `store.ingest/record/read_native/search`, `worker.probe/request`. Additive (SRC-008): `store.ingest_audio`, `store.lineage`, `search(like=)`.
Required: `tide.common` (merged, commit 2c88107). Requested from nobody else. Tell C to use `store.lineage` for `bank.sources`; tell T that `worker.request` ops are `health|submit|status|cancel` and `tide.worker.probe` feeds the `health` op.

## Tasks and waves

| ID | Task | Files (exclusive) | Depends | Tier | Acceptance |
| --- | --- | --- | --- | --- | --- |
| S1 | Store core: layout, native WAV facts/writer, record validation, ingest, read, lineage | `tide/store/{layout,native_wav,record,ingest,read,lineage}.py`, `tests/sources/test_store_unit.py` | common | standard | `test_store_acceptance.py` non-search tests pass |
| S3 | Wire protocol, client, probe, `python -m tide.worker probe` | `tide/worker/*`, `tests/sources/test_protocol_unit.py` | common | standard | `test_probe_acceptance.py` passes |
| S4 | Inference core without torch: catalog, rights, jobs, server, serve.py | `inference/tide_inference/{catalog,rights,jobs,server,serve,backend}.py`, `tests/sources/test_jobs_unit.py` | S3 protocol signatures, S1 for default promote | mid (threads, cancellation) | `test_worker_acceptance.py` passes |
| S2 | Index, descriptors, search | `tide/store/{index,descriptors,search}.py`, `tests/sources/test_search_unit.py` | S1 | standard | search acceptance tests pass |
| S5 | Real backend and isolated env: pyproject, uv.lock, setup.sh, serve.sh, fetch, `sa3_backend.py`, real CPU smoke | `inference/{pyproject.toml,uv.lock,setup.sh,serve.sh}`, `inference/tide_inference/{sa3_backend,fetch}.py` | S4 | mid | env builds; `import stable_audio_3` works; CPU smoke take ingested or exact blocker recorded |
| S6 | Evaluation: real acceptance runner, CLAP/search evaluation | `inference/tide_inference/evaluate_real.py`, `inference/evaluate/*`, `tests/sources/fixtures/`, `tests/sources/test_search_quality.py` | S2, S5 | standard | default test run skips real test; search ranking measured; CLAP result or impediment recorded |
| L | Lead: `docs/sources.md`, integration, evidence, NOTES | docs, plan | all | lead | final checks below |

Waves: **1** = S1, S3, S4 in parallel (S4 injects `promote` until S1 merges). **2** = S2, S5 (after S1, S4 merged). **3** = S6, then lead docs and integration.

## Final checks (lead)
1. `python -m pytest tests/sources -q` all pass, real test skipped with blocker record while the GPU is blocked.
2. `python -m tide.worker probe` on this machine prints the mismatch blocker.
3. `inference/setup.sh` built the env; CPU smoke result (or blocker) recorded in `docs/models.md`.
4. Search query ranking table and CLAP verdict in `docs/sources.md`.
5. AC3 status stays OPEN with rerun command `TIDE_REAL_GPU=1 inference/evaluate/real_acceptance.sh --model <id>`.
