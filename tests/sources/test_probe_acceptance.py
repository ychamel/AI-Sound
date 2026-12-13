"""Health probing: the device state is rechecked on every call, bounded, and never raises."""

from __future__ import annotations

import shutil
import stat
import time

import pytest

from tide.worker import probe
from tide.worker.probe import device_probe

SYSTEM_PATH = "/usr/bin:/bin"
MISMATCH = "Failed to initialize NVML: Driver/library version mismatch\nNVML library version: 595.112\n"


@pytest.fixture
def fake_smi(tmp_path, monkeypatch):
    def install(stdout: str = "", code: int = 0, sleep: float = 0.0) -> None:
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir(exist_ok=True)
        script = bin_dir / "nvidia-smi"
        sleep_bin, cat_bin = (
            shutil.which("sleep", path=SYSTEM_PATH),
            shutil.which("cat", path=SYSTEM_PATH),
        )
        script.write_text(
            f"#!/bin/sh\n{sleep_bin} {sleep}\n{cat_bin} <<'EOF'\n{stdout}EOF\nexit {code}\n"
        )
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
        monkeypatch.setenv("PATH", str(bin_dir))

    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.chdir(
        tmp_path
    )  # relative socket paths keep clear of the AF_UNIX length limit
    monkeypatch.setenv("TIDE_WORKER_SOCKET", "none.sock")
    return install


def test_driver_mismatch_reports_both_versions_and_next_action(fake_smi):
    fake_smi(MISMATCH, code=18)
    state = device_probe()
    assert state["available"] is False
    assert "mismatch" in state["reason"].lower() and state["nvml"] == "595.112"
    assert state["total_vram_mb"] is None and state["free_vram_mb"] is None
    assert state["next_action"]


def test_working_gpu_reports_vram(fake_smi):
    fake_smi("NVIDIA GeForce RTX 4090, 24564, 23000, 570.1\n")
    state = device_probe()
    assert state["available"] is True and state["gpu"] == "NVIDIA GeForce RTX 4090"
    assert (state["total_vram_mb"], state["free_vram_mb"]) == (24564, 23000)


def test_missing_tool_and_hanging_tool_are_bounded(fake_smi):
    assert "nvidia-smi" in device_probe()["reason"]
    fake_smi("", sleep=30)
    started = time.monotonic()
    state = device_probe(timeout_s=1.0)
    assert (
        time.monotonic() - started < 5
        and state["available"] is False
        and "timed out" in state["reason"]
    )


def test_overlong_socket_path_is_reported_not_raised(fake_smi, monkeypatch):
    fake_smi(MISMATCH, code=18)
    monkeypatch.setenv("TIDE_WORKER_SOCKET", "/" + "x" * 120 + "/w.sock")
    health = probe()
    assert health["available"] is False and "socket" in health["reason"].lower()


def test_probe_without_service_returns_health_shape(fake_smi):
    fake_smi(MISMATCH, code=18)
    health = probe()
    for key in (
        "available",
        "reason",
        "device",
        "total_vram_mb",
        "free_vram_mb",
        "model",
        "revision",
        "warm",
        "queue_depth",
    ):
        assert key in health
    assert health["available"] is False and health["service"] == "stopped"
    assert health["gpu"]["nvml"] == "595.112" and health["next_action"]
    assert health["model"] is None and health["queue_depth"] is None
