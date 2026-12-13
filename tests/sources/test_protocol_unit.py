"""Unit coverage for worker.v1 framing, validation, client timeouts, and probing."""

from __future__ import annotations

import socket
import stat
import threading
from collections.abc import Callable
from importlib import import_module
from pathlib import Path

import pytest

from tide.common import TideError
from tide.worker import client
from tide.worker import probe as worker_probe
from tide.worker.probe import device_probe
from tide.worker.protocol import (
    MAX_SEED,
    check_params,
    decode,
    encode,
    failure,
    socket_path,
    success,
)

probe_module = import_module("tide.worker.probe")


def _serve_once(
    path: Path, respond: Callable[[dict], bytes | dict | None]
) -> tuple[threading.Thread, list[dict]]:
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(path))
    listener.listen(1)
    received: list[dict] = []

    def serve() -> None:
        with listener:
            connection, _ = listener.accept()
            with connection:
                data = bytearray()
                while b"\n" not in data:
                    part = connection.recv(4096)
                    if not part:
                        return
                    data.extend(part)
                request = decode(bytes(data))
                received.append(request)
                reply = respond(request)
                if isinstance(reply, dict):
                    connection.sendall(encode(reply))
                elif reply is not None:
                    connection.sendall(reply)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    return thread, received


def _join(thread: threading.Thread, path: Path) -> None:
    thread.join(timeout=2)
    if path.exists():
        path.unlink()
    assert not thread.is_alive()


def _valid_submit(**overrides: object) -> dict:
    return {
        "project": "/workspace/game",
        "kind": "ingredient",
        "prompt": "rain on a metal roof",
        "seed": 12,
        "duration_s": 0.75,
        **overrides,
    }


def test_socket_path_precedence_length_and_fallback() -> None:
    selected = socket_path(
        {"TIDE_WORKER_SOCKET": "relative.sock", "XDG_RUNTIME_DIR": "/run/user/1000"}
    )
    assert selected == Path("relative.sock")
    assert socket_path({"XDG_RUNTIME_DIR": "/run/user/1000"}) == Path(
        "/run/user/1000/tide-worker.sock"
    )
    assert socket_path({"XDG_RUNTIME_DIR": "x" * 101}) == Path(".tide/worker.sock")
    with pytest.raises(TideError) as caught:
        socket_path({"TIDE_WORKER_SOCKET": "/" + "x" * 101})
    assert caught.value.code == "INVALID_INPUT"
    assert caught.value.path == "TIDE_WORKER_SOCKET"
    assert "shorter or relative" in caught.value.hint and "AF_UNIX" in caught.value.hint


def test_encode_decode_roundtrip_and_envelope_errors() -> None:
    request = {"version": 1, "id": "abc-1", "op": "health", "params": {}}
    assert encode(request).endswith(b"\n")
    assert b" " not in encode(request)
    assert decode(encode(request)) == request
    assert decode(encode(success("abc-1", {"available": True}))) == success(
        "abc-1", {"available": True}
    )
    failed = failure(
        "abc-1", {"code": "INVALID_INPUT", "path": "params.x", "message": "bad"}
    )
    assert decode(encode(failed))["ok"] is False

    invalid_messages = (
        b"{not json\n",
        b'{"version":1,"op":"health","params":{}}\n',
        b'{"version":1,"id":"","op":"health","params":{}}\n',
        b'{"version":1,"id":3,"op":"health","params":{}}\n',
        b'{"version":1,"id":"ok"}\n',
        b'{"version":1,"id":"ok","op":"health"}\n',
    )
    for line in invalid_messages:
        with pytest.raises(TideError) as caught:
            decode(line)
        assert caught.value.code == "INVALID_INPUT"
    with pytest.raises(TideError) as unsupported:
        decode(b'{"version":2,"id":"x","op":"health","params":{}}\n')
    assert unsupported.value.code == "UNSUPPORTED_VERSION"
    assert "supported version is 1" in unsupported.value.message


def test_check_params_rejects_structural_errors_and_accepts_valid_values() -> None:
    valid = _valid_submit(
        seed=MAX_SEED,
        conditioning_id="a" * 64,
        tags=["rain"],
        settings={"variation": 0.3},
    )
    assert check_params("submit", valid) is valid
    params = {"job_id": "job-1"}
    assert check_params("status", params) is params

    invalid_cases = (
        (
            {
                "project": "relative",
                **{k: v for k, v in _valid_submit().items() if k != "project"},
            },
            "params.project",
        ),
        (_valid_submit(prompt=""), "params.prompt"),
        (_valid_submit(prompt="  "), "params.prompt"),
        (_valid_submit(seed=True), "params.seed"),
        (_valid_submit(seed=-1), "params.seed"),
        (_valid_submit(seed=MAX_SEED + 1), "params.seed"),
        (_valid_submit(duration_s=float("nan")), "params.duration_s"),
        (_valid_submit(duration_s=float("inf")), "params.duration_s"),
        (_valid_submit(duration_s=0), "params.duration_s"),
        (_valid_submit(conditioning_id="bad"), "params.conditioning_id"),
        (_valid_submit(tags="rain"), "params.tags"),
        (_valid_submit(extra=True), "params.extra"),
    )
    for params, expected_path in invalid_cases:
        with pytest.raises(TideError) as caught:
            check_params("submit", params)
        assert caught.value.code == "INVALID_INPUT"
        assert caught.value.path == expected_path

    with pytest.raises(TideError) as missing:
        check_params("cancel", {})
    assert missing.value.path == "params.job_id"
    with pytest.raises(TideError) as health:
        check_params("health", {"unexpected": 1})
    assert health.value.path == "params.unexpected"


def test_client_passes_unknown_string_ops_to_server(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    path = Path("worker.sock")

    def reject_unknown(request: dict) -> dict:
        return failure(
            request["id"],
            {
                "code": "INVALID_INPUT",
                "path": "op",
                "message": "Unknown worker operation.",
            },
        )

    thread, received = _serve_once(path, reject_unknown)
    with pytest.raises(TideError) as caught:
        client.request("mystery", {"custom": [1, 2]}, socket=str(path))
    _join(thread, path)
    assert caught.value.code == "INVALID_INPUT"
    assert received[0]["op"] == "mystery" and received[0]["params"] == {
        "custom": [1, 2]
    }


def test_client_rejects_bad_reply_ids_and_truncated_replies(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    path = Path("worker.sock")
    thread, _ = _serve_once(path, lambda request: success("wrong-id", {}))
    with pytest.raises(TideError) as mismatched:
        client.request("health", {}, socket=str(path))
    _join(thread, path)
    assert mismatched.value.code == "INVALID_INPUT" and mismatched.value.path == "id"

    thread, _ = _serve_once(path, lambda request: b'{"version":1,"id":"truncated"')
    with pytest.raises(TideError) as truncated:
        client.request("health", {}, socket=str(path))
    _join(thread, path)
    assert truncated.value.code == "WORKER_UNAVAILABLE"
    assert (
        str(path) in truncated.value.message
        and truncated.value.hint == "inference/serve.sh --model <id>"
    )


def test_client_timeout_is_bounded_with_stub_server_thread(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    path = Path("slow.sock")
    release = threading.Event()

    def wait_for_release(request: dict) -> None:
        release.wait(timeout=2)

    thread, _ = _serve_once(path, wait_for_release)
    try:
        with pytest.raises(TideError) as caught:
            client.request("health", {}, timeout_s=0.05, socket=str(path))
        assert caught.value.code == "WORKER_UNAVAILABLE"
        assert "timed out" in caught.value.message.lower()
        assert caught.value.hint == "inference/serve.sh --model <id>"
    finally:
        release.set()
        _join(thread, path)


def _fake_smi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str | None
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    if body is not None:
        command = bin_dir / "nvidia-smi"
        command.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        command.chmod(command.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setattr(probe_module, "_kernel_module_version", lambda: "595.99.02")


def test_device_probe_missing_timeout_and_driver_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_smi(tmp_path, monkeypatch, None)
    missing = device_probe()
    assert missing["available"] is False
    assert (
        "nvidia-smi" in missing["reason"]
        and "no NVIDIA driver tooling on PATH" in missing["reason"]
    )

    _fake_smi(tmp_path, monkeypatch, "exec /bin/sleep 2\n")
    timed_out = device_probe(timeout_s=0.05)
    assert timed_out["available"] is False and "timed out" in timed_out["reason"]

    _fake_smi(
        tmp_path,
        monkeypatch,
        "printf '%s\\n' 'Failed to initialize NVML: Driver/library version mismatch' "
        "'NVML library version: 595.112' >&2\nexit 18\n",
    )
    mismatch = device_probe()
    assert mismatch["available"] is False
    assert "595.99.02" in mismatch["reason"] and "595.112" in mismatch["reason"]
    assert mismatch["nvml"] == "595.112" and mismatch["next_action"]
    assert mismatch["total_vram_mb"] is None and mismatch["free_vram_mb"] is None


def test_device_probe_uses_first_gpu_and_reports_other_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_smi(
        tmp_path,
        monkeypatch,
        "printf '%s\\n' 'NVIDIA Example, 12000, 9000, 595.112' 'NVIDIA Other, 24000, 22000, 595.112'\n",
    )
    gpu = device_probe()
    assert gpu["available"] is True and gpu["gpu"] == "NVIDIA Example"
    assert (gpu["total_vram_mb"], gpu["free_vram_mb"]) == (12000, 9000)

    _fake_smi(
        tmp_path,
        monkeypatch,
        "printf '%s\\n' 'permission denied by driver' >&2\nexit 7\n",
    )
    failed = device_probe()
    assert (
        failed["available"] is False
        and "permission denied by driver" in failed["reason"]
    )


def test_kernel_module_version_skips_architecture_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    version_file = tmp_path / "version"
    version_file.write_text(
        "NVRM version: NVIDIA UNIX Open Kernel Module for x86_64  595.99.02  Release Build\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(probe_module, "_KERNEL_VERSION_FILE", version_file)
    assert probe_module._kernel_module_version() == "595.99.02"


def test_probe_returns_stopped_and_error_health_without_raising(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unavailable(*args: object, **kwargs: object) -> None:
        raise TideError("WORKER_UNAVAILABLE", "sock", "refused", "start it")

    monkeypatch.setattr(probe_module, "request", unavailable)
    gpu = {
        "available": False,
        "reason": "NVIDIA driver/library version mismatch: kernel module 595.99.02, NVML 595.112",
        "driver": None,
        "kernel_module": "595.99.02",
        "nvml": "595.112",
        "gpu": None,
        "total_vram_mb": None,
        "free_vram_mb": None,
        "next_action": "Reload the matching kernel module.",
    }
    monkeypatch.setattr(probe_module, "device_probe", lambda timeout_s: gpu)
    stopped = worker_probe()
    assert stopped["service"] == "stopped" and stopped["available"] is False
    assert stopped["gpu"] is gpu and stopped["next_action"] == gpu["next_action"]
    assert "worker not running" in stopped["reason"] and "595.112" in stopped["reason"]

    def invalid_reply(*args: object, **kwargs: object) -> None:
        raise TideError("INVALID_INPUT", "x", "bad response")

    monkeypatch.setattr(probe_module, "request", invalid_reply)
    failed = worker_probe()
    assert failed["service"] == "error" and "bad response" in failed["reason"]
