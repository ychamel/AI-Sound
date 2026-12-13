"""Explicit download of a pinned Stable Audio snapshot, separate from serving."""

import argparse
import json
import os
import sys
from importlib import import_module
from pathlib import Path
from typing import Any

from tide_inference.catalog import ModelEntry, catalog


def _fetch(entry: ModelEntry, home: Path, *, dry_run: bool) -> None:
    os.environ["HF_HOME"] = str(home / "hf")
    os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
    hub = import_module("huggingface_hub")
    token = os.environ.get("HF_TOKEN") or False
    info = hub.HfApi(token=token).model_info(
        entry.repo, revision=entry.revision, files_metadata=True
    )
    if info.sha != entry.revision:
        raise ValueError("Hub revision mismatch")
    sizes = {item.rfilename: item.size for item in info.siblings}
    for name, size in sizes.items():
        print(f"{name}  {size} bytes")
    print(f"{entry.repo}@{info.sha}  {sum(sizes.values())} bytes", flush=True)
    if dry_run:
        return

    target = home / "models" / entry.model_id
    marker = target / "revision.json"
    marker.unlink(missing_ok=True)
    hub.snapshot_download(
        repo_id=entry.repo, revision=info.sha, local_dir=target, token=token
    )
    # A snapshot interrupted midway must never become eligible for loading.
    for name, size in sizes.items():
        if (target / name).stat().st_size != size:
            raise OSError(f"Incomplete file {name}")
    marker.write_text(
        json.dumps({"version": 1, "repo": entry.repo, "revision": info.sha}) + "\n",
        encoding="utf-8",
    )


def _failure(entry: ModelEntry, exc: Exception) -> str:
    response: Any = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    reason = type(exc).__name__
    if status:
        reason += f" HTTP {status}"
    message = f"Cannot fetch {entry.repo}@{entry.revision} ({reason})."
    if entry.gated:
        return f"{message} Accept the terms at https://huggingface.co/{entry.repo} and supply HF_TOKEN for that account."
    return f"{message} Check connectivity, available disk space and repository access."


def main(argv: list[str] | None = None) -> int:
    """List sizes first, then download unless --dry-run is selected."""
    entries = catalog()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, choices=entries)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    entry = entries[args.model]
    data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    home = Path(os.environ.get("TIDE_INFERENCE_HOME", data / "tide" / "inference"))
    try:
        _fetch(entry, home, dry_run=args.dry_run)
    except Exception as exc:  # noqa: BLE001 - Hub exception strings may contain private request data
        print(_failure(entry, exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
