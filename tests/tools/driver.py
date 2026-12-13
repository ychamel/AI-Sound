"""Subprocess entry for tests: install the fake libraries, then run the real adapter.

Usage: `python tests/tools/driver.py <tide args…>` (same arguments as `python -m tide`).
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1])]

import fakelib  # noqa: E402

fakelib.install()

from tide.__main__ import main  # noqa: E402

raise SystemExit(main(sys.argv[1:]))
