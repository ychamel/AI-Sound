"""Approved snapshots are immutable and verified on every read."""

from hashlib import sha256
from pathlib import Path

import pytest

from tide.common import TideError
from tide.core.pins import PinView, load_pin, resolve_pin, save_pin


def test_round_trip_and_damage(tmp_path: Path) -> None:
    data = b"saved bytes"
    key = sha256(data).hexdigest()
    view = PinView(
        manifest={
            "target": "cue:tone",
            "categories": {"source": {"tone": {"hash": key}}},
            "refs": {"cue": {"tone": key}},
        },
        docs={"cue": {"tone": {"seed": 42}}},
        audio={key: data},
        traces={"scene": {"frames": 10}},
    )
    path = save_pin(tmp_path, "approved", view)
    saved = resolve_pin(tmp_path, "approved")
    assert saved.manifest == load_pin(tmp_path, "approved")
    assert (
        saved.docs == view.docs
        and saved.audio == view.audio
        and saved.traces == view.traces
    )
    with pytest.raises(TideError, match="PIN_CONFLICT"):
        save_pin(tmp_path, "approved", view)
    (path.parent / "audio" / f"{key}.wav").write_bytes(b"corrupt")
    with pytest.raises(TideError, match="PIN_CONFLICT") as error:
        resolve_pin(tmp_path, "approved")
    assert error.value.hint


@pytest.mark.parametrize("name", ["missing", "..", "../escape", ""])
def test_invalid_or_missing(tmp_path: Path, name: str) -> None:
    with pytest.raises(TideError, match="PIN_CONFLICT"):
        resolve_pin(tmp_path, name)
