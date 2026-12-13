# Music workstream notes (keep current)

State: ALL MERGED (T1-T7). tests/music 213 pass + AC4 evidence script (tests/music/ac4_evidence.py, 12 PASS) + Core examples green against real build. No listening review done (no sfx-specialist in team). Next: WORKSTREAM_DONE.

Next: on APPROVED spawn T1, T2, T3 (worktree: true), merge each after its tests pass, then T4+T5, T6, T7.

Env: run tests with the shared venv `/home/ychamel/Projects/MetaHarness-next/.dev/mh-home/tool-data/p_7vzkrw7lgpfd/tide-venv-root/venv/bin/python -m pytest tests/music -q` from the worktree root.

Contract notes to tell others: Core: `music_layers`, `schedule`, stem gain not applied (MUS-006). Godot: `spec/transport.md` is the rule they mirror. Sources: sidecars follow rights.v1; 24-bit 96 kHz mono WAV.
