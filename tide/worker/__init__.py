"""Lightweight client for the optional local inference worker (standard library only, no model imports)."""

from tide.worker.client import request
from tide.worker.probe import probe

__all__ = ["probe", "request"]
