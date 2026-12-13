"""Lazy access to the C, S and R libraries so handlers import nothing at module load."""

from __future__ import annotations

import importlib
from types import ModuleType

LIBRARIES = {"core": "tide.core", "store": "tide.store", "worker": "tide.worker", "release": "tide.release"}


def library(name: str) -> ModuleType:
    """Import and return one library module; absence raises `TideError(INTERNAL_ERROR…)` (T1 refines)."""
    return importlib.import_module(LIBRARIES[name])
