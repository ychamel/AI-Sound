# Music workstream notes (keep current)

State: W1 merged (T1 clock, T2 instruments, T3 transport; 141 tests green). W2 dispatched: T4 validate+compile, T5 render. Next: T6 example+bake, T7 docs.

Next: on APPROVED spawn T1, T2, T3 (worktree: true), merge each after its tests pass, then T4+T5, T6, T7.

Env: run tests with the shared venv `/home/ychamel/Projects/MetaHarness-next/.dev/mh-home/tool-data/p_7vzkrw7lgpfd/tide-venv-root/venv/bin/python -m pytest tests/music -q` from the worktree root.

Contract notes to tell others: Core: `music_layers`, `schedule`, stem gain not applied (MUS-006). Godot: `spec/transport.md` is the rule they mirror. Sources: sidecars follow rights.v1; 24-bit 96 kHz mono WAV.
