"""Worker start command: `inference/serve.sh --model <id> [--revision <sha>] [--device cuda|cpu] [--socket path] [--attestation file]`."""

from __future__ import annotations


def main(argv: list[str] | None = None) -> int:
    raise NotImplementedError


if __name__ == "__main__":
    raise SystemExit(main())
