---
name: py-check
description: "Python checks without installing anything into your venv: ruff lint, ruff format --check, mypy, byte-compile and pytest on given files, resolving imports against an existing venv (default $MH_TOOL_DATA/sources-venv). Caches/temp files go under tool data, not the source tree or /tmp."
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
through PYTHONPATH. **Nothing is installed into the target venv.** Temp files, caches, pytest
basetemp and `.pyc` files (PYTHONPYCACHEPREFIX) stay under `$MH_TOOL_DATA/py-check/`, so nothing
goes to `/tmp` and no `__pycache__`/`.pytest_cache` appears in the source tree. Only `--fix` writes sources.

## Run

```
.mh/tools/py-check/run.sh <lint|format|types|compile|test|all|version> [--venv PATH] [--src DIR]... [--fix] FILE_OR_DIR... [-- EXTRA_ARGS...]
```

| command | runs | exit |
|---|---|---|
| `lint` | `ruff check` (`--fix` applies fixes) | ruff's |
| `format` | `ruff format --check --diff` (`--fix` rewrites the files) | ruff's |
| `types` | `mypy` | mypy's |
| `compile` | byte-compiles with the target interpreter (`compileall`): the "build" check for scripts | 0 ok, 1 syntax error |
| `test` | the target venv's `pytest -p no:cacheprovider --basetemp <tool data>` | pytest's |
| `all` | compile, lint, format, types; every one runs even after a failure; last line `py-check: compile ok, lint ok, format FAIL, types ok` | 1 if any failed |
| `version` | prints ruff, mypy and target-python versions | 0 |

- `--venv PATH`: the venv mypy resolves imports from and that `compile`/`test` run in.
  It must already have what the code needs (sources-venv has numpy, scipy, jsonschema, pytest). Default `$MH_TOOL_DATA/sources-venv`, or set `PY_CHECK_VENV`.
- `--src DIR` (repeatable): extra first-party import roots (MYPYPATH for mypy, PYTHONPATH for `test`), e.g. the repo root
  when you check `inference/tide_inference/*.py`, which imports `tide.*`.
- `-- ARGS`: passed straight to the underlying tool, e.g. `types ... -- --strict` or `lint ... -- --output-format concise`, `test ... -- -q -k name`.
- Bad usage exits 2.

**Path:** the tool lives in the main checkout at `/home/ychamel/AI-sound/.mh/tools/py-check/run.sh`.
Goal worktrees branched before the tool was committed have no `.mh/tools/py-check/`, so call it by that
absolute path from inside your worktree (it checks the files of the folder you run it in).

Run it from the checkout root (or the package's parent folder). ruff picks up `[tool.ruff]` from the
nearest `pyproject.toml`/`ruff.toml`, and mypy reads `mypy.ini`/`[tool.mypy]` from the current folder.
With no config, ruff 0.17's built-in default rule set applies, and it is broad: it includes I (isort), UP, SIM,
FURB, PTH and more. A project that wants a narrower gate sets `[tool.ruff.lint] select = [...]`.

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

Tests and a build check (G1 fixture scripts; T1 tests, from the checkout root):

```
$ .mh/tools/py-check/run.sh compile tests/godot/fixture/make_bank.py tests/godot/fixture/test_make_bank.py
compiled 2 path(s) with Python 3.14.4
$ .mh/tools/py-check/run.sh test tests/tools/test_ops_registry.py tests/tools/test_ops_project.py -- -q
```

Without `--src ..`, mypy reports `Cannot find implementation or library stub for module named "tide.common"`.

## Adding stubs

When mypy says `Library stubs not installed for "X"`, add the pinned stub package (and any of its
non-runtime deps) to `stubs.txt`. The next run reinstalls automatically.
