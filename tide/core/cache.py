"""Disposable dry renders and traces, indexed by their dependency digests."""

import io
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from tide.common import CHANNELS, canonical_json
from tide.core.ports import Doc

RENDERER_REV = "tide-v1"


class Cache:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.metrics = {
            stage: {"hits": 0, "misses": 0} for stage in ("cue", "stem", "trace")
        }

    def summary(self) -> Doc:
        totals = {
            field: sum(count[field] for count in self.metrics.values())
            for field in ("hits", "misses")
        }
        return dict(totals, by_stage=self.metrics)

    def _path(self, key: str, stage: str) -> Path:
        ext = "json" if stage == "trace" else "npy"
        return self.root / stage / f"{key}.{ext}"

    def _read(self, key: str, stage: str) -> bytes | None:
        path = self._path(key, stage)
        try:
            data = path.read_bytes()
            if sha256(data).hexdigest() == path.with_suffix(".sha256").read_text(
                encoding="ascii"
            ):
                return data
        except (OSError, UnicodeError):
            pass
        return None

    def _store(self, key: str, stage: str, data: bytes) -> None:
        path = self._path(key, stage)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Concurrent readers can see a miss, never a partial render.
        with TemporaryDirectory(dir=path.parent) as tmp:
            scratch = Path(tmp) / path.name
            scratch.write_bytes(data)
            scratch.replace(path)
            scratch.write_text(sha256(data).hexdigest(), encoding="ascii")
            scratch.replace(path.with_suffix(".sha256"))

    def has(self, key: str, stage: str = "cue") -> bool:
        return self._read(key, stage) is not None

    def get_audio(
        self, key: str, stage: str = "cue", frames: int | None = None
    ) -> np.ndarray | None:
        data = self._read(key, stage)
        if data:
            try:
                audio = np.load(io.BytesIO(data), allow_pickle=False)
                if (
                    isinstance(audio, np.ndarray)
                    and audio.dtype == np.float32
                    and audio.ndim == 2
                    and audio.shape[1] == CHANNELS
                    and (frames is None or len(audio) == frames)
                    and np.isfinite(audio).all()
                ):
                    self.metrics[stage]["hits"] += 1
                    return audio
            except (ValueError, EOFError, OSError):
                pass
        self.metrics[stage]["misses"] += 1
        return None

    def put_audio(self, key: str, audio: np.ndarray, stage: str = "cue") -> None:
        stream = io.BytesIO()
        np.save(stream, np.asarray(audio, dtype=np.float32), allow_pickle=False)
        self._store(key, stage, stream.getvalue())

    def get_trace(self, key: str) -> Doc | None:
        data = self._read(key, "trace")
        if data:
            try:
                trace = json.loads(data)
                if isinstance(trace, dict):
                    self.metrics["trace"]["hits"] += 1
                    return trace
            except ValueError:
                pass
        self.metrics["trace"]["misses"] += 1
        return None

    def put_trace(self, key: str, trace: Doc) -> None:
        self._store(key, "trace", canonical_json(trace).encode())
