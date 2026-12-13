from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT / "inference", Path(__file__).parent):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from wavs import tone, write_pcm_wav


def rights(game: str = "allow", pack: str = "allow") -> dict:
    return {
        "holder": "Test Author",
        "license": "original work",
        "evidence": ["test statement by Test Author"],
        "game": game,
        "pack": pack,
        "attribution": "",
    }


def metadata(
    tags=None, pitch_hz=None, parents=None, origin="tests", prompt=None, **rights_kw
) -> dict:
    return {
        "tags": list(tags or []),
        "pitch_hz": pitch_hz,
        "parents": list(parents or []),
        "provenance": {
            "kind": "recording",
            "origin": origin,
            "input_hashes": [],
            "settings": {},
            "tools": {"tests": "1"},
            "rights": rights(**rights_kw),
            **({"prompt": prompt} if prompt else {}),
        },
    }


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir()
    return root


@pytest.fixture
def wav_dir(tmp_path: Path) -> Path:
    d = tmp_path / "wavs"
    d.mkdir()
    return d


@pytest.fixture
def make_wav(wav_dir: Path):
    def make(
        name: str, rate: int = 48000, audio=None, bits: int = 16, floating: bool = False
    ) -> Path:
        data = tone(rate, 0.25, 440.0) if audio is None else audio
        return write_pcm_wav(wav_dir / name, rate, data, bits, floating)

    return make
