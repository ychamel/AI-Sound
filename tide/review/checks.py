"""Composition of decoded-audio, proof, diagnostics and engine checks (stub; T8)."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def run_checks(bank: Path, out: Path, *, review: Path | None, engine: Path | None,
               game_bank: Path | None = None) -> dict[str, Any]:
    raise NotImplementedError("T8")
