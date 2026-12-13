"""Run release acceptance steps from a checkout and record reproducible evidence."""

import argparse
import json
import shlex
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.evidence.steps import STEPS, run


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path("examples/tide_gate"))
    parser.add_argument("--out", type=Path, default=Path("build/evidence"))
    parser.add_argument("--cli", default=shlex.join([sys.executable, "-m", "tide"]))
    parser.add_argument(
        "--only", nargs="+", choices=STEPS, help="Run selected steps and prerequisites"
    )
    parser.add_argument(
        "--godot-command",
        help="Command with {bank} and {out} placeholders, or accepts --bank PATH --out DIR",
    )
    args = parser.parse_args()
    evidence = run(
        args.project.resolve(),
        args.out.resolve(),
        shlex.split(args.cli),
        args.only,
        args.godot_command,
    )
    print(json.dumps(evidence))
    return int(any(row["status"] == "failed" for row in evidence["steps"]))


if __name__ == "__main__":
    raise SystemExit(main())
