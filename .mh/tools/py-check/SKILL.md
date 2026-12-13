---
name: py-check
description: "Lint, format-check and type-check Python files: ruff check, ruff format --check and mypy on given files or dirs, with imports resolved against an existing venv (default $MH_TOOL_DATA/sources-venv) without modifying it. Use for a per-file lint/type gate."
made_by: toolsmith
asked_by: src-s4-inference
why: S4 needs type check and lint/format, and neither ruff nor mypy/pyright is on PATH or in sources-venv
---

# py-check

Pinned **ruff 0.17.7** and **mypy 2.4.1** in their own venv (`$MH_TOOL_DATA/py-check/venv`).
They are installed with uv on first use, and reinstalled when `tools.txt` or `stubs.txt` in this folder change.
mypy runs with `--python-executable <target venv>/bin/python`, so `numpy`, `scipy`, `jsonschema`,
`pytest` and the rest resolve from the target venv. Typing stubs (`types-jsonschema`, `scipy-stubs`
and its deps) live in `$MH_TOOL_DATA/py-check/stubs` and are put on the target interpreter's path
through PYTHONPATH. **Nothing is installed into the target venv.** Temp files and caches stay under
`$MH_TOOL_DATA/py-check/` (no `/tmp`).

## Run

```
.mh/tools/py-check/run.sh <lint|format|types|all|version> [--venv PATH] [--src DIR]... [--fix] FILE_OR_DIR... [-- EXTRA_ARGS...]
```

| command | runs | exit |
|---|---|---|
| `lint` | `ruff check` (`--fix` applies fixes) | ruff's |
| `format` | `ruff format --check --diff` (`--fix` rewrites the files) | ruff's |
| `types` | `mypy` | mypy's |
| `all` | all three, every one runs even after a failure; last line `py-check: lint ok, format FAIL, types ok` | 1 if any failed |
| `version` | prints ruff, mypy and target-python versions | 0 |

- `--venv PATH`: the venv whose packages mypy resolves imports from. Default `$MH_TOOL_DATA/sources-venv`, or set `PY_CHECK_VENV`.
- `--src DIR` (repeatable): extra first-party import roots for mypy (MYPYPATH), e.g. the repo root
  when you check `inference/tide_inference/*.py`, which imports `tide.*`.
- `-- ARGS`: passed straight to the underlying tool, e.g. `types ... -- --strict` or `lint ... -- --select E,F,I,B,UP`.
- Bad usage exits 2.

Run it from the checkout root (or the package's parent folder). ruff picks up `[tool.ruff]` from the
nearest `pyproject.toml`/`ruff.toml`, and mypy reads `mypy.ini`/`[tool.mypy]` from the current folder.
With no config, ruff's defaults (E4, E7, E9, F) and mypy's defaults apply.

## Worked example (S4 inference package)

```
$ cd <worktree>/inference
$ .mh/tools/py-check/run.sh version
ruff 0.17.7
mypy 2.4.1 (compiled: yes)
target: Python 3.14.4 at $MH_TOOL_DATA/sources-venv

$ .mh/tools/py-check/run.sh types --src .. tide_inference/catalog.py tide_inference/rights.py
Success: no issues found in 2 source files

$ .mh/tools/py-check/run.sh all --src .. tide_inference/
== lint
...ruff findings...
== format
...diffs...  7 files would be reformatted, 1 file already formatted
== types
Success: no issues found in 8 source files
py-check: lint FAIL, format FAIL, types ok        (exit 1)

$ .mh/tools/py-check/run.sh format --fix tide_inference/catalog.py   # apply formatting
```

Without `--src ..`, mypy reports `Cannot find implementation or library stub for module named "tide.common"`.

## Adding stubs

When mypy says `Library stubs not installed for "X"`, add the pinned stub package (and any of its
non-runtime deps) to `stubs.txt`. The next run reinstalls automatically.
