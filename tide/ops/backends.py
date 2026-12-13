"""Lazy access to the C, S and R libraries so handlers import nothing at module load."""

from __future__ import annotations

import importlib
from types import ModuleType

from tide.common import TideError

LIBRARIES = {
    "core": "tide.core",
    "store": "tide.store",
    "worker": "tide.worker",
    "release": "tide.release",
}


def library(name: str) -> ModuleType:
    """Import and return one library module without importing it at adapter load time."""
    if name not in LIBRARIES:
        raise TideError(
            "INTERNAL_ERROR",
            "",
            f"unknown library {name!r}",
            "Use one of: " + ", ".join(LIBRARIES),
        )
    module_name = LIBRARIES[name]
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError as error:
        if error.name != module_name:
            raise
        raise TideError(
            "INTERNAL_ERROR",
            module_name,
            f"library {name!r} is not installed",
            f"Install the package that provides {module_name}.",
        ) from error
