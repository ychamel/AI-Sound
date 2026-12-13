# Release workflow

## Rights and exports

Game and pack permission are evaluated separately for every asset and its transitive inputs. A game grant never implies pack permission. Missing or unknown rights, missing evidence, an explicit deny, unverified model terms, or unresolved lineage exclude the affected material for that use.

Each export writes `bank.json`, `rights.json`, and `provenance.json` under `exports/<use>/`. The rights report records `use`, the source bank hash, included asset IDs, excluded asset IDs with reasons and affected references, affected events, and attributions. It also records the source bank hash and incomplete scenes. Read the report beside an export to see why material was included or excluded.

## Brief to bank to export

Run the documented CLI operations from the project root, with the virtual environment activated (or `python` replaced by `.venv/bin/python`). Each command writes below its `--out` directory in its own subfolder, so one `--out build` serves audition, check and export. `--json` accepts the same operation arguments as flags when a command is being scripted.

1. Check that the local CPU path and worker are visible:

   ```sh
   python -m tide health
   ```

2. Validate the authoring project and its references:

   ```sh
   python -m tide validate --project examples/tide_gate
   ```

3. Build the gate cue, footstep event family, and replay scene into separate review banks:

   ```sh
   python -m tide build --project examples/tide_gate --out build/gate_chime --target cue:gate_chime
   python -m tide build --project examples/tide_gate --out build/footstep --target event:footstep
   python -m tide build --project examples/tide_gate --out build/replay --target scene:replay
   ```

   Each bank and its audio are written below the requested output directory.

4. Materialize an A/B listening page from the replay bank:

   ```sh
   python -m tide audition --bank build/replay/bank/bank.json --out build
   ```

   The review page and comparison data land in `build/review/`.

5. Check the review and its decoded audio; the report lands in `build/check/report.json`:

   ```sh
   python -m tide check --bank build/replay/bank/bank.json --out build --review build/review/review.json
   ```

6. Export each intended use independently:

   ```sh
   python -m tide export --bank build/replay/bank/bank.json --out build --use game
   python -m tide export --bank build/replay/bank/bank.json --out build --use pack
   ```

   The verified banks, rights reports, provenance records, traces, and allowed audio land under `build/exports/game/` and `build/exports/pack/`.

## Reproduce evidence and curate files

Install the project and test dependencies, then run the acceptance runner, report, and curation commands:

```sh
uv venv .venv
uv pip install --python .venv/bin/python -e ".[test]"
.venv/bin/python scripts/integrate.py --project examples/tide_gate --out build/evidence
.venv/bin/python scripts/report.py --evidence build/evidence/evidence.json --out docs/report.md
.venv/bin/python scripts/curate.py --evidence build/evidence/evidence.json --out deliverables
```

The runner writes `build/evidence/evidence.json`, logs, and its listed artifacts. The report is date-free and records the runner head, commands, measurements, OPEN reasons, available listening notes, suppressed review renders, and known limitations. Curation keeps verified game and pack exports, pack-cleared renders and a complete notes-free review page. `deliverables/MANIFEST.json` hashes the curated files; `deliverables/SUPPRESSED.json` records renders omitted by pack clearance or an incomplete page. The total bundle size is reported, with a warning above 100 MB; it does not block curation.
