"""Torch-free checks of the pinned model boundary and download policy."""

import json
import os
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from tide_inference import fetch, sa3_backend
from tide_inference.backend import Cancelled, GenerationSpec
from tide_inference.catalog import catalog
from tide_inference.sa3_backend import StableAudio3Backend

from tide.common import TideError

ENTRY = catalog()["stable-audio-3-small-sfx-base"]


@pytest.fixture
def snapshot(tmp_path, monkeypatch):
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    path = tmp_path / ENTRY.model_id
    path.mkdir()
    (path / "revision.json").write_text(json.dumps({"revision": ENTRY.revision}))
    return path


@pytest.mark.parametrize("revision", [None, "bad json", '{"revision":"other"}'])
def test_invalid_snapshot(snapshot, revision):
    marker = snapshot / "revision.json"
    if revision is None:
        marker.unlink()
    else:
        marker.write_text(revision)
    loader = Mock()
    backend = StableAudio3Backend(
        ENTRY.model_id, ENTRY.revision, "cpu", str(snapshot.parent), loader=loader
    )
    with pytest.raises(TideError) as err:
        backend.load()
    assert err.value.code == "MODEL_UNAVAILABLE"
    loader.assert_not_called()


def test_unpinned_request(snapshot):
    (snapshot / "revision.json").write_text(json.dumps({"revision": "0" * 40}))
    backend = StableAudio3Backend(ENTRY.model_id, "0" * 40, "cpu", str(snapshot.parent))
    with pytest.raises(TideError, match="revision"):
        backend.load()


def test_device_probe(snapshot, monkeypatch):
    monkeypatch.setattr(
        sa3_backend,
        "import_module",
        lambda _: SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False)),
    )
    monkeypatch.setattr(
        sa3_backend,
        "device_probe",
        lambda: {"reason": "driver mismatch", "next_action": "check driver"},
    )
    backend = StableAudio3Backend(
        ENTRY.model_id, ENTRY.revision, "cuda", str(snapshot.parent)
    )
    with pytest.raises(TideError, match="driver mismatch") as err:
        backend.load()
    assert err.value.code == "MODEL_UNAVAILABLE"


@pytest.mark.parametrize(
    ("device", "precision", "half"),
    [("cpu", None, False), ("cuda", None, True), ("cuda", "fp32", False)],
)
def test_local_encoder_and_checkpoint(snapshot, monkeypatch, device, precision, half):
    item = {"type": "t5gemma", "config": {"repo_id": "gated", "subfolder": "encoder"}}
    config = {"model": {"conditioning": {"configs": [item]}}}
    (snapshot / "model_config.json").write_text(json.dumps(config))
    library = Mock()

    def load(name):
        assert os.environ["HF_HUB_OFFLINE"] == "1"
        if name == "torch":
            return SimpleNamespace(
                cuda=SimpleNamespace(
                    is_available=lambda: True, synchronize=lambda: None
                )
            )
        assert name in {"stable_audio_3", "stable_audio_3.loading_utils"}
        return library

    monkeypatch.setattr(sa3_backend, "import_module", load)
    backend = StableAudio3Backend(
        ENTRY.model_id,
        ENTRY.revision,
        device,
        str(snapshot.parent),
        precision=precision,
    )
    assert backend.load() >= 0
    item["config"]["model_path"] = str(snapshot.resolve())
    library.load_diffusion_cond.assert_called_once_with(
        config, str(snapshot / "model.safetensors"), device=device, model_half=half
    )
    library.StableAudioModel.from_pretrained.assert_not_called()


class Stub:
    def __init__(self):
        self.model_config = {"sample_size": 100000}

    def generate(self, callback, **kwargs):
        self.args = kwargs
        for i in range(kwargs["steps"]):
            callback({"i": i})
        tensor = Mock()
        tensor.cpu.return_value.numpy.return_value = np.array(
            [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]]
        )
        return [tensor]


@pytest.fixture
def loaded(snapshot):
    model = Stub()
    backend = StableAudio3Backend(
        ENTRY.model_id,
        ENTRY.revision,
        "cpu",
        str(snapshot.parent),
        loader=lambda *_: model,
    )
    backend.load()
    return backend, model


@pytest.mark.parametrize(
    "edit", [{"init_noise_level": 0.3}, {"inpaint_start_s": 0, "inpaint_end_s": 1}]
)
def test_generation(loaded, edit):
    backend, model = loaded
    settings = {"sampler": "pingpong", "steps": 2, "cfg_scale": 1.5, **edit}
    audio = np.zeros((12, 1))
    spec = GenerationSpec("ingredient", "bells", 47, 2, settings, 48000, audio)
    progress = Mock()
    result = backend.generate(spec, progress, lambda: False)
    args = model.args
    assert (args["prompt"], args["seed"], args["duration"]) == ("bells", 47, 2)
    assert (args["steps"], args["cfg_scale"], args["sampler_type"]) == (
        2,
        1.5,
        "pingpong",
    )
    if "init_noise_level" in edit:
        assert args["init_noise_level"] == 0.3
        rate, source = args["init_audio"]
    else:
        assert "init_audio" not in args
        assert args["inpaint_mask_start_seconds"] == 0
        assert args["inpaint_mask_end_seconds"] == 1
        rate, source = args["inpaint_audio"]
    assert rate == 48000 and source.dtype == np.float32
    np.testing.assert_array_equal(source, audio)
    assert result.rate == 44100 and result.audio.dtype == np.float32
    assert result.settings["precision"] == "fp32"
    np.testing.assert_array_equal(result.audio, [[1, 0], [0, 1], [0, 0]])
    assert result.peak_vram_mb is None and not result.warm and result.inference_s > 0
    assert backend.memory() == {"free_vram_mb": None, "total_vram_mb": None}
    assert backend.generate(spec, progress, lambda: False).warm


@pytest.mark.parametrize("stop", ["encode prompt", "sample", "decode", "transfer"])
def test_cancel(loaded, stop):
    backend, _ = loaded
    stages = []
    spec = GenerationSpec("ingredient", "bells", 47, 2, {})
    with pytest.raises(Cancelled):
        backend.generate(
            spec, lambda _, stage: stages.append(stage), lambda: stop in stages
        )
    assert stages[-1] == stop
    if stop == "sample":
        assert stages.count("sample") == 1


def test_fetch(snapshot, monkeypatch, capsys):
    monkeypatch.setenv("TIDE_INFERENCE_HOME", str(snapshot))
    monkeypatch.setenv("HF_TOKEN", "private")
    for key in ("HF_HOME", "HF_HUB_DISABLE_IMPLICIT_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    hub = Mock()
    hub.HfApi.return_value.model_info.return_value = SimpleNamespace(
        sha=ENTRY.revision, siblings=[SimpleNamespace(rfilename="weights", size=3)]
    )
    monkeypatch.setattr(fetch, "import_module", lambda _: hub)
    args = ["--model", ENTRY.model_id]
    assert fetch.main([*args, "--dry-run"]) == 0
    hub.snapshot_download.assert_not_called()
    target = snapshot / "models" / ENTRY.model_id

    def download(**kwargs):
        assert "3 bytes" in capsys.readouterr().out
        assert kwargs["revision"] == ENTRY.revision and kwargs["local_dir"] == target
        target.mkdir(parents=True)
        (target / "weights").write_bytes(b"abc")

    hub.snapshot_download.side_effect = download
    assert fetch.main(args) == 0
    marker = (target / "revision.json").read_text()
    assert json.loads(marker)["revision"] == ENTRY.revision and "private" not in marker
    hub.HfApi.side_effect = RuntimeError("private")
    assert fetch.main(["--model", "stable-audio-3-small-sfx"]) != 0
    error = capsys.readouterr().err
    assert (
        "private" not in error
        and "HF_TOKEN" in error
        and "https://huggingface.co/stabilityai/stable-audio-3-small-sfx" in error
    )


def test_cuda_memory_and_timing_boundaries(snapshot, monkeypatch):
    cuda = Mock()
    cuda.is_available.return_value = True
    cuda.mem_get_info.return_value = (1024**2, 4 * 1024**2)
    cuda.max_memory_allocated.return_value = 2 * 1024**2
    cuda.max_memory_reserved.return_value = 3 * 1024**2
    monkeypatch.setattr(
        sa3_backend, "import_module", lambda _: SimpleNamespace(cuda=cuda)
    )
    backend = StableAudio3Backend(
        ENTRY.model_id,
        ENTRY.revision,
        "cuda",
        str(snapshot.parent),
        loader=lambda *_: Stub(),
    )
    backend.load()
    assert backend.memory() == {"free_vram_mb": 1, "total_vram_mb": 4}
    cuda.reset_mock()
    result = backend.generate(
        GenerationSpec("ingredient", "bell", 123, 2, {}), Mock(), lambda: False
    )
    assert [call[0] for call in cuda.mock_calls] == [
        "reset_peak_memory_stats",
        "synchronize",
        "max_memory_allocated",
        "max_memory_reserved",
    ]
    assert result.peak_vram_mb == 2
    assert result.settings["peak_vram_reserved_mb"] == 3
