"""Handlers for the sources operations (stub until the owning task lands)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

HANDLERS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {}
