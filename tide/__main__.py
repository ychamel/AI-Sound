"""Entry point for Tide operations and long-lived process commands."""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    """Dispatch the MCP, review server, or operation command lazily."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "mcp":
        from tide.mcp.server import serve

        return serve(sys.stdin, sys.stdout, sys.stderr)
    if arguments and arguments[0] == "serve":
        from tide.review.server import main_serve

        return main_serve(arguments)

    from tide.ops.cli import main as run_operation

    return run_operation(arguments)


if __name__ == "__main__":
    raise SystemExit(main())
