"""Exercise the live review server and Web Audio transport in Chromium."""

import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from typing import Any, NoReturn

import pytest
from fixtures import make_replay_review, pulse_stem, write_wave

from tide.common.constants import SAMPLE_RATE
from tide.common.wav import read_wav, write_wav
from tide.review.server import start

SCRIPTS = Path(__file__).parent.resolve() / "browser"
RUNNER = SCRIPTS.parents[2] / ".mh/tools/headless-browser/run.sh"
OUT = SCRIPTS / "out"
OPEN = OUT / "OPEN.txt"
SCREENSHOT = OUT / "review.png"
FRAMES = 4 * SAMPLE_RATE


def _review(root: Path) -> Path:
    review = make_replay_review(root, frames=FRAMES, with_trace=False)
    # The full replay's duck and gate marker would fall outside this excerpt.
    doc = json.loads(review.read_text(encoding="utf-8"))
    doc["markers"] = [{"frame": FRAMES // 2, "label": "B change"}]
    del doc["metrics"]
    review.write_text(json.dumps(doc), encoding="utf-8")
    profile = doc["profiles"]["B"]
    score = root / profile["layers"]["score"]
    mix = root / profile["mix"]
    _, stem = read_wav(score)
    _, total = read_wav(mix)
    second = slice(FRAMES // 2, None)
    total[second] -= stem[second] / 2
    stem[second] /= 2
    write_wav(score, stem)
    write_wav(mix, total)
    return review


def _replace_after_save(root: Path, finished: Event) -> bool:
    # Saving the UI note signals that the playhead is parked in the loop.
    while not finished.wait(0.02):
        if (root / "notes.json").exists():
            replacement = root / "replacement.wav"
            write_wave(replacement, pulse_stem(FRAMES))
            replacement.replace(root / "B_pulse.wav")
            return True
    return False


def _blocked(reason: str) -> NoReturn:
    message = f"OPEN: {reason}"
    OPEN.write_text(message + "\n", encoding="utf-8")
    pytest.skip(message)


def _browser(url: str, script: str, *options: str) -> dict[str, Any]:
    command = [
        str(RUNNER),
        url,
        str(SCRIPTS / script),
        "--viewport",
        "390x844",
        *options,
    ]
    try:
        run = subprocess.run(
            command, check=False, capture_output=True, text=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        _blocked(str(exc))
    if not run.stdout.strip() and run.returncode:
        _blocked(f"{RUNNER} exited {run.returncode}: {run.stderr.strip()}")
    report = json.loads(run.stdout)
    for error in report["errors"]:
        if error.startswith("chrome exited early"):
            _blocked(error)
    assert run.returncode == 0 and report["ok"] and not report["errors"], run.stdout
    result = report["result"]
    if "blocked" in result:
        _blocked(result["blocked"])
    print(script, result)
    return result


def test_review_browser(tmp_path: Path) -> None:
    OUT.mkdir(exist_ok=True)
    OPEN.unlink(missing_ok=True)
    SCREENSHOT.unlink(missing_ok=True)
    server = start(_review(tmp_path))
    try:
        finished = Event()
        with ThreadPoolExecutor(max_workers=1) as pool:
            replaced = pool.submit(_replace_after_save, tmp_path, finished)
            try:
                playback = _browser(server.url, "playback.js")
            finally:
                finished.set()
            assert replaced.result()
        # A fresh page and browser profile must reconstruct the note from disk.
        loaded = _browser(server.url, "reload.js", "--screenshot", str(SCREENSHOT))
        assert loaded["revision"] == playback["revision"]
        note = loaded["note"]
        assert note["text"] == playback["text"]
        assert note["frame"] == playback["frame"]
        assert note["profile"] == "B"
        mix_hash = hashlib.sha256((tmp_path / "B.wav").read_bytes()).hexdigest()
        assert note["audio_sha256"] == mix_hash
        assert SCREENSHOT.stat().st_size > 0
    finally:
        server.shutdown()
