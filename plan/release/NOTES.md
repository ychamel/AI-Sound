# R lead notes (keep current)
Plan approved with ARC-010 corrections. Branch mh/ejowyf4n/lead-release @ a091e89 (T1 closure f958cf6 + T2 projection cb855c7 merged; 28 tests pass).
Run tests: `uv run --no-sync python -m pytest tests/release -q --tb=no` (direct .venv/bin/python and `2>&1 | tail` pipes are refused by the sandbox hook).
In flight: rel-t5-evidence (W1), rel-t3-export, rel-t10-clearance (W2).
Next: merge → T6 runner (after T5), T4 verify (after T3), T7 report/curate (after T6,T10), T8 rights cases (after T3), then W4 end-to-end after upstream merges.
