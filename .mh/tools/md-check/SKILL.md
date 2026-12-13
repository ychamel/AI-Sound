---
name: md-check
description: "Lint and format-check Markdown files (markdownlint-cli2 + prettier --check), check-only unless --fix. Pinned node packages live in $MH_TOOL_DATA/md-check; nothing is installed into the project. Use as a docs gate."
made_by: toolsmith
asked_by: mus-t7-docs
why: docs-only tasks need a Markdown lint/format check, and no markdownlint or prettier is installed in the shared test environment
---

# md-check

Pinned **markdownlint-cli2 0.24.2** (markdownlint 0.42.2) and **prettier 3.10.2**. They're installed
with the machine's Node 24 npm into `$MH_TOOL_DATA/md-check/node_modules` on first use, and
reinstalled when `package.json` here changes. The npm cache and temp files are under
`$MH_TOOL_DATA/md-check/`. **Nothing is installed in the project and no file is written unless you pass `--fix`.**

## Run

```
.mh/tools/md-check/run.sh <lint|format|all|version> [--fix] FILE... [-- EXTRA_ARGS...]
```

| command | runs | exit |
|---|---|---|
| `lint` | `markdownlint-cli2 FILE...` (`file:line:col error MDxxx/rule message`) | 0 clean, 1 findings |
| `format` | `prettier --check FILE...` | 0 clean, 1 would reformat |
| `all` | both (both run); last line `md-check: lint FAIL, format ok` | 1 if any failed |
| `version` | prints both versions | 0 |
| `--fix` | `markdownlint-cli2 --fix` / `prettier --write`: the only mode that edits files | |

Bad usage exits 2. `-- ARGS` go to the underlying tool. To see what prettier would change without
writing anything, use `$MH_TOOL_DATA/md-check/node_modules/.bin/prettier FILE | diff FILE -`.

Config: markdownlint-cli2 reads `.markdownlint-cli2.jsonc` / `.markdownlint.json(c)/.yaml` from the
file's folder upward, and prettier reads `.prettierrc*`. With none, markdownlint's defaults apply.
Those include **MD013 line length 80, which also counts lines inside code blocks**. A project that wants a
different limit adds e.g. `.markdownlint.jsonc` with `{"MD013": {"line_length": 120, "code_blocks": false}}`.
prettier's default `proseWrap: "preserve"` never rewraps prose.

## Worked example (music docs)

```
$ cd <worktree>
$ .mh/tools/md-check/run.sh version
markdownlint-cli2 v0.24.2
prettier 3.10.2

$ .mh/tools/md-check/run.sh all docs/music.md
== lint
docs/music.md:14:81 error MD013/line-length Line length [Expected: 80; Actual: 81]
docs/music.md:122:81 error MD013/line-length Line length [Expected: 80; Actual: 158]
== format
All matched files use Prettier code style!
md-check: lint FAIL, format ok                    (exit 1; file unchanged)
```
