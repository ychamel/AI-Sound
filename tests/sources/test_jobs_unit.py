"""Focused worker tests with controllable cancellation and promotion boundaries."""

from __future__ import annotations

import json
import socket
import stat
from pathlib import Path
from threading import Event
from time import monotonic, sleep

import pytest
from conftest import metadata
from fakes import FakeBackend
from tide_inference import serve
from tide_inference.backend import GenerationSpec
from tide_inference.catalog import catalog, validate_request
from tide_inference.jobs import JobQueue
from tide_inference.rights import load_attestation, model_contribution
from tide_inference.server import WorkerServer

from tide import store
from tide.common import TideError, read_wav
from tide.worker.protocol import TERMINAL_STATES, decode

MODEL = "stable-audio-3-small-sfx"
PARAMS = {"kind": "ingredient", "prompt": "tap", "seed": 9, "duration_s": 0.25}


def finish(queue: JobQueue, job_id: str) -> dict:
    deadline = monotonic() + 5
    while monotonic() < deadline:
        job = queue.status(job_id)
        if job["state"] in TERMINAL_STATES:
            return job
        sleep(0.005)
    pytest.fail(f"Job {job_id} did not finish")


def test_fifo_double_cancel_and_discard_late_result():
    started, release = Event(), Event()
    order = []

    def run(job_id, params, progress, cancelled):
        order.append(job_id)
        started.set()
        assert release.wait(5)
        return {"source_id": "discard"}

    queue = JobQueue(run)
    try:
        a, b, c, d = [queue.submit({})["job_id"] for _ in range(4)]
        assert started.wait(5)
        assert queue.status(d)["queue_position"] == 3
        assert queue.cancel(b) == queue.cancel(b) == queue.status(b)
        assert queue.status(d)["queue_position"] == 2
        assert queue.cancel(a)["state"] == queue.cancel(a)["state"] == "cancelling"
        release.set()
        result = finish(queue, a)
        assert result["state"] == "cancelled" and "source_id" not in result
        assert finish(queue, d)["state"] == "succeeded"
        assert order == [a, c, d] and queue.depth() == 0
    finally:
        release.set()
        queue.close()


def test_bounded_history_and_exception_fields():
    expected = TideError(
        "MODEL_UNAVAILABLE", "model", "Unavailable", "Choose another model."
    )

    def run(job_id, params, progress, cancelled):
        if params:
            raise params["error"]
        return {}

    queue = JobQueue(run)
    try:
        first = queue.submit({"error": expected})["job_id"]
        assert finish(queue, first)["error"] == expected.as_dict()
        second = queue.submit({"error": RuntimeError("first line\nprivate detail")})[
            "job_id"
        ]
        error = finish(queue, second)["error"]
        assert error["code"] == "CHECK_FAILED" and error["message"] == "first line"
        for _ in range(499):
            last = queue.submit({})["job_id"]
        finish(queue, last)
        assert queue.status(second)["state"] == "failed"
        with pytest.raises(TideError, match="JOB_NOT_FOUND"):
            queue.status(first)
    finally:
        queue.close()


@pytest.mark.parametrize("before_commit", [True, False])
def test_cancel_at_commit_boundary(project, monkeypatch, before_commit):
    monkeypatch.chdir(project)
    entered, release = Event(), Event()
    promoted = []
    backend = FakeBackend(step_s=0)

    def pause():
        entered.set()
        assert release.wait(5)

    def promote(root, rate, audio, meta):
        if not before_commit:
            pause()
        promoted.append(meta)
        return {"source_id": "a" * 64}

    if before_commit:
        monkeypatch.setattr(backend, "tool_versions", lambda: pause() or {"fake": "1"})
    server = WorkerServer(backend, Path("job.sock"), promote=promote)
    server.start()
    try:
        job_id = server._submit({**PARAMS, "project": str(project)})["job_id"]
        assert entered.wait(5)
        state = server._queue.cancel(job_id)["state"]
        release.set()
        done = finish(server._queue, job_id)
        if before_commit:
            assert state == "cancelling" and done["state"] == "cancelled"
            assert not promoted and not list(project.rglob("*.wav"))
        else:
            assert state == "running" and done["state"] == "succeeded"
            assert len(promoted) == 1 and read_wav(Path(done["preview"]))[0] == 48000
        assert server._queue.cancel(job_id) == done
    finally:
        release.set()
        server.stop()


def test_conditioned_generation_preserves_ancestors(project, make_wav, monkeypatch):
    monkeypatch.chdir(project)
    root = store.ingest(project, make_wav("root.wav"), metadata())["source_id"]
    parent = store.ingest(
        project, make_wav("child.wav", rate=44100), metadata(parents=[root])
    )["source_id"]
    server = WorkerServer(FakeBackend(step_s=0), Path("condition.sock"))
    server.start()
    try:
        job = server._submit(
            {
                **PARAMS,
                "project": str(project),
                "conditioning_id": parent,
                "settings": {"inpaint_start_s": 0, "inpaint_end_s": 0.1},
            }
        )
        sid = finish(server._queue, job["job_id"])["source_id"]
        rec = store.record(project, sid)
        assert rec["parents"] == rec["provenance"]["input_hashes"] == [parent]
        assert set(store.lineage(project, [sid])) == {root, parent, sid}
        assert rec["provenance"]["settings"]["inpaint_end_s"] == 0.1
    finally:
        server.stop()


def test_stale_socket_permissions_and_live_listener(project, monkeypatch):
    monkeypatch.chdir(project)
    path = Path("test.sock")
    with socket.socket(socket.AF_UNIX) as stale:
        stale.bind(str(path))
    server = WorkerServer(FakeBackend(), path)
    server.start()
    try:
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        with pytest.raises(TideError):
            WorkerServer(FakeBackend(), path).start()
        assert path.is_socket()
    finally:
        server.stop()
        server.stop()
    assert not path.exists()
    path.write_text("keep")
    with pytest.raises(TideError):
        WorkerServer(FakeBackend(), path).start()
    assert path.read_text() == "keep"


@pytest.mark.parametrize(
    "payload",
    [b"bad\n", b"\xff\n", b"x" * (1 << 20) + b"\n"],
    ids=["json", "utf8", "size"],
)
def test_invalid_lines(project, monkeypatch, payload):
    monkeypatch.chdir(project)
    server = WorkerServer(FakeBackend(), Path("test.sock"))
    server.start()
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(5)
            client.connect("test.sock")
            client.sendall(payload)
            reply = decode(client.makefile("rb").readline())
            assert not reply["ok"] and reply["error"]["code"] == "INVALID_INPUT"
    finally:
        server.stop()


def test_owner_permissions_and_evidence(project):
    path = project / "owner.json"
    owner = {
        "holder": "Studio",
        "game": "allow",
        "pack": "deny",
        "evidence": ["Studio licence statement"],
    }
    path.write_text(json.dumps(owner))
    entry = catalog()[MODEL]
    spec = GenerationSpec(**PARAMS, settings={})
    for source in (None, path):
        doc = model_contribution(
            entry, spec, {"dtype": "float32"}, {}, [], load_attestation(source)
        )
        rights = doc["rights"]
        assert rights["game"] == ("allow" if source else "unknown")
        assert rights["pack"] == ("deny" if source else "unknown")
        assert entry.revision in rights["evidence"][0] and str(
            project
        ) not in json.dumps(doc)
        assert all(name in rights["attribution"] for name in entry.licenses)
        assert doc["settings"]["dtype"] == "float32"
    for bad in (
        {"holder": ""},
        {"game": True},
        {"pack": "yes"},
        {"evidence": []},
        {"evidence": [str(project)]},
        {"evidence": ["hf_private"]},
    ):
        path.write_text(json.dumps({**owner, **bad}))
        with pytest.raises(TideError, match="INVALID_INPUT"):
            load_attestation(path)


def test_model_defaults_and_limits():
    entries = catalog()
    assert len(entries) == 6
    assert validate_request(entries[MODEL], PARAMS) == {
        "steps": 8,
        "cfg_scale": 1.0,
        "sampler": "pingpong",
    }
    assert validate_request(entries[MODEL + "-base"], PARAMS) == {
        "steps": 50,
        "cfg_scale": 7.0,
        "sampler": "euler",
    }
    with pytest.raises(TideError, match="MODEL_UNAVAILABLE") as error:
        validate_request(entries[MODEL], {**PARAMS, "kind": "music"})
    assert "small-music" in error.value.hint
    for settings in (
        {"steps": True},
        {"cfg_scale": float("nan")},
        {"sampler": "other"},
        {"inpaint_end_s": 0.1},
        {"inpaint_start_s": 0.1, "inpaint_end_s": 0.1},
        {"init_noise_level": 1.2},
    ):
        with pytest.raises(TideError, match="INVALID_INPUT"):
            validate_request(
                entries[MODEL],
                {**PARAMS, "settings": settings, "conditioning_id": "a" * 64},
            )


def test_launch_errors_are_json(monkeypatch, capsys):
    expected = TideError(
        "MODEL_UNAVAILABLE", "model", "Missing weights.", "Fetch the model."
    )

    def unavailable(*args):
        raise expected

    monkeypatch.setattr(serve, "_backend", unavailable)
    args = ["--model", MODEL, "--socket", "worker.sock"]
    assert serve.main(args + ["--revision", "main"]) != 0
    assert json.loads(capsys.readouterr().err)["code"] == "INVALID_INPUT"
    assert serve.main(args) != 0
    assert json.loads(capsys.readouterr().err) == expected.as_dict()


def test_failed_promotion_cleans_staged_preview(project, monkeypatch):
    monkeypatch.chdir(project)
    error = TideError("INVALID_INPUT", "rights.game", "Conflict.", "Check permissions.")

    def reject(*args):
        raise error

    server = WorkerServer(FakeBackend(step_s=0), Path("reject.sock"), promote=reject)
    server.start()
    try:
        job = server._submit({**PARAMS, "project": str(project)})
        done = finish(server._queue, job["job_id"])
        assert done["state"] == "failed" and done["error"] == error.as_dict()
        assert not any(path.is_file() for path in project.rglob("*"))
    finally:
        server.stop()


def test_ready_line_and_shutdown(project, monkeypatch, capsys):
    monkeypatch.chdir(project)
    monkeypatch.setenv("TIDE_INFERENCE_HOME", str(project))
    backend = FakeBackend()

    def build(model_id, revision, device, models_dir, precision):
        assert model_id == MODEL and revision == catalog()[MODEL].revision
        assert device == "cpu" and models_dir == project / "models"
        assert precision is None
        backend.model_id = model_id
        backend.revision = revision
        return backend

    monkeypatch.setattr(serve, "_backend", build)
    monkeypatch.setattr(WorkerServer, "serve_forever", lambda server: None)
    assert (
        serve.main(["--model", MODEL, "--device", "cpu", "--socket", "ready.sock"]) == 0
    )
    assert json.loads(capsys.readouterr().out) == {
        "ready": True,
        "model": MODEL,
        "revision": backend.revision,
        "device": backend.device,
        "socket": "ready.sock",
        "load_s": 0.001,
    }
    assert not Path("ready.sock").exists()


def test_preview_publish_failure_keeps_committed_result(project, monkeypatch, caplog):
    monkeypatch.chdir(project)
    source_id = "b" * 64

    def fail_publish(staging, target):
        assert staging.is_file() and target.name == f"{source_id}.wav"
        raise OSError("cache unavailable")

    def promote(*args):
        return {"source_id": source_id}

    monkeypatch.setattr(Path, "replace", fail_publish)
    server = WorkerServer(FakeBackend(step_s=0), Path("publish.sock"), promote=promote)
    server.start()
    try:
        job = server._submit({**PARAMS, "project": str(project)})
        done = finish(server._queue, job["job_id"])
        assert done["state"] == "succeeded" and done["source_id"] == source_id
        assert done["preview"] is None and source_id in caplog.text
        assert not list(project.rglob("*.wav"))
    finally:
        server.stop()
