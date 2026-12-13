"""Shared fixtures for the tools tests."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS_DIR = Path(__file__).resolve().parent
ROOT = TOOLS_DIR.parents[1]
DRIVER = TOOLS_DIR / "driver.py"


@pytest.fixture
def fake_libs():
    """Install fake C/S/R libraries for in-process calls and restore the originals afterwards."""
    import tide

    names = ("core", "store", "worker", "release")
    saved_modules = {n: sys.modules.get(f"tide.{n}") for n in names}
    saved_attrs = {n: getattr(tide, n, None) for n in names}
    sys.path.insert(0, str(TOOLS_DIR))
    try:
        import fakelib

        fakelib.install()
        yield
    finally:
        sys.path.remove(str(TOOLS_DIR))
        for n in names:
            if saved_modules[n] is None:
                sys.modules.pop(f"tide.{n}", None)
            else:
                sys.modules[f"tide.{n}"] = saved_modules[n]
            if saved_attrs[n] is None:
                if hasattr(tide, n):
                    delattr(tide, n)
            else:
                setattr(tide, n, saved_attrs[n])


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A minimal project directory the fake core accepts."""
    root = tmp_path / "proj"
    root.mkdir()
    (root / "palette.json").write_text(
        json.dumps({"version": 1, "kind": "palette", "id": "demo"}), encoding="utf-8"
    )
    return root


def run_driver(*argv: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Run `python tests/tools/driver.py argv…` with the fakes installed."""
    return subprocess.run(
        [sys.executable, str(DRIVER), *argv],
        capture_output=True,
        text=True,
        cwd=cwd or ROOT,
        timeout=60,
        check=False,
    )


def pytest_configure(config: pytest.Config) -> None:
    """Register the marker used by the real-library integration tests."""
    config.addinivalue_line(
        "markers", "integration: runs against the real core, store and worker"
    )
