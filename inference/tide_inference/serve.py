"""Explicit launch command for a single local inference worker."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import cast

from tide.common import TideError
from tide.worker.protocol import socket_path
from tide_inference.backend import Backend
from tide_inference.catalog import PRECISIONS, catalog
from tide_inference.rights import load_attestation
from tide_inference.server import WorkerServer


def _backend(
    model_id: str,
    revision: str,
    device: str,
    models_dir: Path,
    precision: str | None = None,
) -> Backend:
    from tide_inference.sa3_backend import StableAudio3Backend

    return cast(
        Backend,
        StableAudio3Backend(
            model_id, revision, device, str(models_dir), precision=precision
        ),
    )


def main(argv: list[str] | None = None) -> int:
    """Load local weights, announce readiness and wait for shutdown."""
    entries = catalog()
    data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    home = Path(os.environ.get("TIDE_INFERENCE_HOME", data / "tide" / "inference"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, choices=entries)
    parser.add_argument("--revision")
    parser.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    parser.add_argument(
        "--precision",
        choices=PRECISIONS,
        help="model precision (default: fp16 on CUDA, fp32 on CPU)",
    )
    parser.add_argument("--socket", type=Path)
    parser.add_argument("--attestation", type=Path)
    parser.add_argument("--models-dir", type=Path, default=home / "models")
    args = parser.parse_args(argv)
    revision = entries[args.model].revision if args.revision is None else args.revision
    try:
        if not re.fullmatch("[0-9a-fA-F]{40}", revision):
            raise TideError(
                "INVALID_INPUT",
                "revision",
                "Expected a 40-hex revision.",
                "Omit --revision to use the pinned commit.",
            )
        path = args.socket or socket_path()
        owner = load_attestation(args.attestation)
        backend = _backend(
            args.model, revision.lower(), args.device, args.models_dir, args.precision
        )
        server = WorkerServer(backend, path, attestation=owner)
        server.start()
        try:
            print(
                json.dumps(
                    {
                        "ready": True,
                        "model": backend.model_id,
                        "revision": backend.revision,
                        "device": backend.device,
                        "socket": str(path),
                        "load_s": server.load_s,
                    }
                ),
                flush=True,
            )
            server.serve_forever()
        finally:
            server.stop()
    except TideError as exc:
        print(json.dumps(exc.as_dict()), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
