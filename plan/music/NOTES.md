# Music workstream notes (keep current)

State: W1 dispatched (mus-t1-clock, mus-t2-instruments, mus-t3-transport) from commit 2b6c9ae after orchestrator APPROVED (ARC-012 conditions: arbitrary native lengths via rounding, non-loop silence, sampler + performance both in T6, transition vectors published at shared/plan/music/vectors). Next: merge W1, then T4+T5, T6, T7.

Next: on APPROVED spawn T1, T2, T3 (worktree: true), merge each after its tests pass, then T4+T5, T6, T7.

Env: run tests with the shared venv `/home/ychamel/Projects/MetaHarness-next/.dev/mh-home/tool-data/p_7vzkrw7lgpfd/tide-venv-root/venv/bin/python -m pytest tests/music -q` from the worktree root.

Contract notes to tell others: Core: `music_layers`, `schedule`, stem gain not applied (MUS-006). Godot: `spec/transport.md` is the rule they mirror. Sources: sidecars follow rights.v1; 24-bit 96 kHz mono WAV.
