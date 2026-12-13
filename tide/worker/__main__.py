"""Command line entry point for worker health probing."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence

from tide.worker.probe import probe


def main(argv: Sequence[str] | None = None) -> int:
    """Print worker health as one JSON line for the `probe` command."""
    parser = argparse.ArgumentParser(prog="python -m tide.worker")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("probe", help="report worker and local GPU health")
    args = parser.parse_args(argv)
    if args.command != "probe":
        return 2
    print(
        json.dumps(probe(), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
