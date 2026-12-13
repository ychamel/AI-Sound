# Core task plan (workstream C)

Waves (dependency-aware). Lead = lead-core. Each worker runs in its own worktree, commits, reports hash; lead merges into branch mh/ejowyf4n/lead-core.

| Wave | Task | Brief | Files (exclusive) | Worker | Depends |
| --- | --- | --- | --- | --- | --- |
| 0 | Skeleton | done 2c88107 | pyproject, .gitignore, tide/__init__, tide/common, tide/schemas, ports.py | lead | - |
| 1 | T1 DSP + cue render | briefs/T1-dsp.md | tide/core/{dsp,cue_render}.py, tests/core/test_{dsp,cue_render}.py | tiered-worker-v2 | 0 |
| 1 | T2 project, deps, validate, fixtures | briefs/T2-project-validate.md | tide/core/{project,deps,validate}.py, tests/core/{fixtures,test_project,test_deps,test_validate}.py | tiered-worker-v2 | 0 |
| 1 | T4 selection + trace | briefs/T4-trace.md | tide/core/{selection,trace}.py, tests | tiered-mid-worker-v2 | 0 |
| 1 | T5 mixer | briefs/T5-mixer.md | tide/core/{mixer,spatial,ducking}.py, tests | tiered-mid-worker-v2 | 0 |
| 2 | T3 example documents | briefs/T3-examples.md | examples/tide_gate/{palette,mix,cues,events,scenes} | tiered-mid-worker-v2 | T1,T2 |
| 2 | T6 cache + bank + build | briefs/T6-build.md | tide/core/{cache,bank,build,stemkeys,pins}.py | tiered-mid-worker-v2 | T1,T2,T4 |
| 3 | T7 compare | briefs/T7-compare.md | tide/core/compare.py | tiered-worker-v2 | T5,T6 |
| 3 | T8 revision | briefs/T8-revision.md | tide/core/revision.py | tiered-mid-worker-v2 | T6 |
| 4 | Integration (lead) | - | tide/core/__init__.py, docs/authoring.md, tests/core/test_acceptance_scene.py | lead | all, M, S |

Acceptance (lead-owned, written before wave 2 merge, fails against stubs): tests/core/test_acceptance_scene.py
asserts the fixed 20 s proof on the real example (960,000 frames x 5 layers x 2 profiles; exact B envelope 1680/18960/34080;
zero PCM difference outside [480000,534720)), duck-only rebuild with zero cue/stem rerenders, cold==warm hashes, wildlife independence.
It is skipped (OPEN) with a precise reason until tide.music and tide.store are importable.

Interfaces/fakes: tests use fakes from tests/core/fixtures.py (T2). Real S/M integrated in wave 4.
Risk: stem keys depend on M's score internals (we hash score subset); falls back to hashing whole score minus other stems.
