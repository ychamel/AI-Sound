---
name: gd-check
description: "Lint and format-check GDScript (Godot 4) files with gdtoolkit: gdformat --check --diff and gdlint on given files or dirs, check-only unless --fix. Use before tests as a GDScript style gate."
made_by: toolsmith
asked_by: g6-math
why: G6 needs a gdformat/gdlint check on its .gd files, and gdtoolkit is not installed on this machine
---

# gd-check

Pinned **gdtoolkit 4.8.0** (`gdformat`, `gdlint`) in its own venv at `$MH_TOOL_DATA/gd-check/venv`.
It installs with uv on first use and reinstalls when `tools.txt` changes. Temp files stay under
`$MH_TOOL_DATA/gd-check/`. **Source files are never modified unless you pass `--fix`.**

## Run

```
.mh/tools/gd-check/run.sh <format|lint|all|version> [--fix] FILE_OR_DIR... [-- EXTRA_ARGS...]
```

| command | runs | exit |
|---|---|---|
| `format` | `gdformat --check --diff` (prints the diff, writes nothing) | 0 clean, 1 would reformat |
| `format --fix` | `gdformat` (rewrites the files) | 0 |
| `lint` | `gdlint` (`file:line: Error: message (rule)`) | 0 clean, 1 problems |
| `all` | format check, then lint (both run); last line `gd-check: format ok, lint FAIL` | 1 if any failed |
| `version` | prints gdformat and gdlint versions | 0 |

`--fix` only affects `format` (gdlint has no fixer). Bad usage exits 2.
`-- ARGS` go straight to the underlying tool, e.g. `format f.gd -- --line-length=120`.
Directories are walked for `*.gd`.

Config: gdlint reads `gdlintrc` / `.gdlintrc` from the current folder upward. Generate one with
`$MH_TOOL_DATA/gd-check/venv/bin/gdlint --dump-default-config`. The default max line length is 100,
which is also gdformat's wrapping width.

## Worked example (G6 math files)

```
$ cd <g6-math worktree>
$ .mh/tools/gd-check/run.sh version
gdformat 4.8.0
gdlint 4.8.0

$ .mh/tools/gd-check/run.sh all godot/audio/tide_spatial.gd godot/audio/tide_duck.gd godot/checks/check_math.gd
== format
would reformat godot/audio/tide_spatial.gd
--- godot/audio/tide_spatial.gd
+++ godot/audio/tide_spatial.gd
@@ -1,6 +1,7 @@
 ## Distance attenuation and listener-relative panning helpers.
+                      <- gdformat wants two blank lines between top-level blocks
...
3 files would be reformatted, 0 files would be left unchanged.
== lint
godot/checks/check_math.gd:12: Error: Max allowed line length (100) exceeded (max-line-length)
...
Failure: 18 problems found
gd-check: format FAIL, lint FAIL                 (exit 1; files unchanged)

$ .mh/tools/gd-check/run.sh format --fix godot/checks/check_math.gd   # apply formatting
```

gdformat wraps the long `c.expect_near(...)` calls, which also clears gdlint's max-line-length errors.
