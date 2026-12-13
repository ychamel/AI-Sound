"""Worker protocol, jobs, cancellation and offline reuse against a deterministic backend double (worker.v1)."""

from __future__ import annotations

import socket as socketlib
import threading
import time
from pathlib import Path

import pytest
from conftest import metadata
from fakes import FakeBackend
from tide_inference.server import WorkerServer
from wavs import tone

from tide.common import TideError
from tide.store import ingest, ingest_audio, lineage, read_native, record, search
from tide.worker import request
from tide.worker.protocol import decode, encode

DONE = ("cancelled", "succeeded", "failed")


@pytest.fixture
def served(project, monkeypatch):
    monkeypatch.chdir(
        project.parent
    )  # a short relative socket path avoids the AF_UNIX length limit
    backend = FakeBackend()
    server = WorkerServer(backend, Path("w.sock"))
    server.start()
    try:
        yield server, backend, "w.sock", project
    finally:
        server.stop()


def submit(sock, project_dir, **over):
    params = {
        "project": str(project_dir),
        "kind": "ingredient",
        "prompt": "wet footstep",
        "seed": 7,
        "duration_s": 0.5,
        **over,
    }
    return request("submit", params, socket=sock)


def wait_for(sock, job_id, states=DONE, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        job = request("status", {"job_id": job_id}, socket=sock)
        if job["state"] in states:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} stuck: {job}")


def test_health_reports_model_and_state(served):
    _, backend, sock, _ = served
    health = request("health", {}, socket=sock)
    assert (
        health["available"] is True
        and health["model"] == backend.model_id
        and health["revision"] == backend.revision
    )
    assert health["queue_depth"] == 0 and health["warm"] is True


def test_generate_promote_and_reopen_after_shutdown(served):
    server, backend, sock, project = served
    job = submit(sock, project, tags=["footstep"])
    assert job["state"] in ("queued", "running", "succeeded") and job["job_id"]
    done = wait_for(sock, job["job_id"])
    assert done["state"] == "succeeded" and done["progress"] == 1.0
    assert (
        set(done)
        >= {"source_id", "record", "preview", "elapsed_s", "inference_s", "warm"}
        and done["warm"] is False
    )
    sid = done["source_id"]
    assert (
        Path(done["record"]).name == f"{sid}.json" and Path(done["preview"]).is_file()
    )
    rec = record(project, sid)
    prov = rec["provenance"]
    assert (
        prov["kind"],
        prov["prompt"],
        prov["seed"],
        prov["model"],
        prov["revision"],
    ) == ("model", "wet footstep", 7, backend.model_id, backend.revision)
    assert (
        prov["rights"]["game"] == "unknown" and prov["rights"]["pack"] == "unknown"
    )  # no owner attestation given
    assert "Powered by Stability AI" in prov["rights"]["attribution"]
    second = wait_for(sock, submit(sock, project, seed=8)["job_id"])
    assert second["warm"] is True and second["source_id"] != sid
    server.stop()  # worker gone: stored takes still read, search, and the client reports a typed error
    assert read_native(project, sid)[0] == 44100
    assert sid in [h["source_id"] for h in search(project, tags=["footstep"])]
    with pytest.raises(TideError) as err:
        request("health", {}, socket=sock)
    assert err.value.code == "WORKER_UNAVAILABLE" and err.value.hint


def test_two_clients_share_one_queue_without_interference(served):
    _, _backend, sock, project = served
    results: dict[int, dict] = {}

    def client(n: int) -> None:
        job = submit(sock, project, seed=100 + n, prompt=f"take {n}")
        results[n] = wait_for(sock, job["job_id"])

    threads = [threading.Thread(target=client, args=(n,)) for n in range(4)]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    assert {r["state"] for r in results.values()} == {"succeeded"}
    assert len({r["source_id"] for r in results.values()}) == 4
    assert request("health", {}, socket=sock)["queue_depth"] == 0


def test_bad_requests_are_typed_errors(served):
    _, _, sock, project = served
    cases = [
        ({"kind": "voice"}, "params.kind"),
        ({"duration_s": 0}, "params.duration_s"),
        ({"duration_s": 99999}, "params.duration_s"),
        ({"seed": -1}, "params.seed"),
        ({"prompt": ""}, "params.prompt"),
        ({"settings": {"warp": 9}}, "params.settings"),
        ({"conditioning_id": "a" * 64}, "params.conditioning_id"),
        ({"project": "relative/dir"}, "params.project"),
    ]
    for over, path in cases:
        with pytest.raises(TideError) as err:
            submit(sock, project, **over)
        assert (
            err.value.code in ("INVALID_INPUT", "MISSING_SOURCE", "MODEL_UNAVAILABLE")
            and path in err.value.path
        ), (over, err.value)
    with pytest.raises(TideError) as err:
        request("status", {"job_id": "j_nope"}, socket=sock)
    assert err.value.code == "JOB_NOT_FOUND"
    with pytest.raises(TideError) as err:
        request("frobnicate", {}, socket=sock)
    assert err.value.code == "INVALID_INPUT"


def test_raw_protocol_echoes_ids_and_rejects_garbage(served):
    _, _, sock, _ = served

    def raw(payload: bytes) -> dict:
        with socketlib.socket(socketlib.AF_UNIX) as s:
            s.connect(sock)
            s.sendall(payload)
            return decode(s.makefile("rb").readline())

    assert (
        raw(encode({"version": 1, "id": "abc-1", "op": "health", "params": {}}))["id"]
        == "abc-1"
    )
    bad = raw(b"{not json\n")
    assert bad["ok"] is False and bad["error"]["code"] == "INVALID_INPUT"
    assert (
        raw(encode({"version": 2, "id": "x", "op": "health", "params": {}}))["error"][
            "code"
        ]
        == "UNSUPPORTED_VERSION"
    )


def test_progress_is_reported_while_running(served):
    _, backend, sock, project = served
    backend.gate.clear()
    job = submit(sock, project)
    running = wait_for(sock, job["job_id"], states=("running",))
    assert (
        running["state"] == "running"
        and 0.0 <= running["progress"] < 1.0
        and running["stage"]
    )
    backend.gate.set()
    assert wait_for(sock, job["job_id"])["state"] == "succeeded"


def test_cancel_running_and_pending_leave_no_source(served):
    _, backend, sock, project = served
    backend.gate.clear()
    first = submit(sock, project, seed=1)
    wait_for(sock, first["job_id"], states=("running",))
    pending = submit(sock, project, seed=2)
    assert (
        request("status", {"job_id": pending["job_id"]}, socket=sock)["state"]
        == "queued"
    )
    assert (
        request("cancel", {"job_id": pending["job_id"]}, socket=sock)["state"]
        == "cancelled"
    )  # immediate
    assert request("cancel", {"job_id": first["job_id"]}, socket=sock)["state"] in (
        "cancelling",
        "cancelled",
    )
    final = wait_for(sock, first["job_id"])
    assert final["state"] == "cancelled" and "source_id" not in final
    assert (
        request("cancel", {"job_id": first["job_id"]}, socket=sock)["state"]
        == "cancelled"
    )  # idempotent
    backend.gate.set()
    sources = project / "sources"
    assert not sources.exists() or not list(sources.glob("*")), (
        "cancelled work must never be promoted"
    )


def test_model_failure_is_a_failed_job_and_the_worker_survives(served):
    _, _, sock, project = served
    failed = wait_for(sock, submit(sock, project, prompt="boom")["job_id"])
    assert (
        failed["state"] == "failed"
        and failed["error"]["code"]
        and failed["error"]["message"]
    )
    assert (
        wait_for(sock, submit(sock, project, prompt="fine")["job_id"])["state"]
        == "succeeded"
    )


def test_conditioned_take_keeps_its_ancestors(served, make_wav):
    _, _, sock, project = served
    root = ingest(
        project, make_wav("root.wav", audio=tone(48000, 0.2, 200)), metadata()
    )["source_id"]
    cond = ingest(
        project, make_wav("cond.wav"), metadata(tags=["seed-audio"], parents=[root])
    )["source_id"]
    done = wait_for(
        sock,
        submit(sock, project, conditioning_id=cond, settings={"init_noise_level": 0.9})[
            "job_id"
        ],
    )
    assert done["state"] == "succeeded"
    rec = record(project, done["source_id"])
    assert cond in rec["provenance"]["input_hashes"] and rec["parents"] == [cond]
    assert {root, cond, done["source_id"]} == set(lineage(project, [done["source_id"]]))


def test_cancel_crossing_promotion_never_reports_completion_of_cancelled_work(
    project, monkeypatch
):
    monkeypatch.chdir(project.parent)
    entered, release = threading.Event(), threading.Event()
    promoted: list[str] = []

    def slow_promote(project_dir, rate, audio, meta):
        entered.set()
        release.wait(5)
        rec = ingest_audio(project_dir, rate, audio, meta)
        promoted.append(rec["source_id"])
        return rec

    server = WorkerServer(FakeBackend(), Path("p.sock"), promote=slow_promote)
    server.start()
    try:
        job = submit("p.sock", project)
        assert entered.wait(5)
        after_cancel = request("cancel", {"job_id": job["job_id"]}, socket="p.sock")
        release.set()
        final = wait_for("p.sock", job["job_id"])
        if final["state"] == "cancelled":
            assert not promoted and "source_id" not in final
            assert not (project / "sources").exists() or not list(
                (project / "sources").glob("*")
            )
        else:  # the commit point was already passed: the cancel is honestly a no-op
            assert final["state"] == "succeeded" and promoted == [final["source_id"]]
            assert after_cancel["state"] in ("running", "succeeded")
    finally:
        server.stop()
