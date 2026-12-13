# R lead notes (keep current)
Branch mh/ejowyf4n/lead-release @ 7de1324: release library complete (closure, projection, export, provenance, clearance, verify) + scripts/evidence (ac6, engine, exports, hashes). `uv run --no-sync python -m pytest tests/release tests/integration -q` → 105 passed.
In flight: rel-t6-runner (scripts/integrate.py), rel-t8-rights-cases (examples/rights).
Next: T7 report/curate/docs after T6; W4 real end-to-end after upstream (C bank, T CLI, G engine.json) merges into the integration branch; ask G for launch command.
Env: use `uv run --no-sync python -m pytest ...`; no `.venv/bin/python`, no `2>&1 | tail` pipes with it.
