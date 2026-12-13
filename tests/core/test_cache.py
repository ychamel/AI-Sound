"""Disposable audio entries must tolerate truncation and changed samples."""

from pathlib import Path

import numpy as np

from tide.core.cache import Cache


def test_corruption(tmp_path: Path) -> None:
    cache = Cache(tmp_path)
    data = np.ones((10, 2), np.float32)
    key = "a" * 64
    assert cache.get_audio(key) is None
    for damage in (b"broken", b""):
        cache.put_audio(key, data)
        assert cache.has(key)
        np.testing.assert_array_equal(cache.get_audio(key), data)
        path = tmp_path / "cue" / f"{key}.npy"
        path.write_bytes(damage or path.read_bytes()[:-1] + b"x")
        assert cache.get_audio(key) is None
    assert cache.metrics["cue"] == {"hits": 2, "misses": 3}
