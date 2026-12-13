"""Prepare isolated working copies of an authored project for acceptance runs."""

from __future__ import annotations

import shutil
from pathlib import Path


def copy_project(source: str | Path, destination: Path) -> str:
    """Copy a project without its build cache, so builds in the copy start cold.

    Anything on the path to the destination is skipped, so a copy may live inside its source.
    """
    destination = destination.resolve()

    def ignored(directory: str, names: list[str]) -> set[str]:
        skipped = {".tide"} & set(names)
        for name in names:
            path = (Path(directory) / name).resolve()
            if path == destination or path in destination.parents:
                skipped.add(name)
        return skipped

    shutil.copytree(source, destination, ignore=ignored)
    return str(destination)
