"""Exercise the copied project tools through the CLI with a real socket and fake model."""

from __future__ import annotations

import json
import shlex
import shutil
import site
import subprocess
import venv
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / ".mh/tools"


@pytest.fixture
def consumer(tmp_path: Path) -> Path:
    root = tmp_path / "consumer project"
    for name in ("tide", "tide-generate"):
        shutil.copytree(TOOLS / name, root / ".mh/tools" / name)
    return root


@pytest.fixture
def tool_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = tmp_path / "tool data" / ("deeply-nested-" * 8)
    monkeypatch.setenv("MH_TOOL_DATA", str(data))
    monkeypatch.delenv("TIDE_WORKER_SOCKET", raising=False)
    monkeypatch.delenv("TIDE_INFERENCE_HOME", raising=False)
    return data


def run(consumer: Path, name: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(consumer / ".mh/tools" / name / "run.sh"), *args],
        cwd=consumer,
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )


def test_wrapper_usage_and_install_argument(consumer: Path, tool_data: Path) -> None:
    for args in ((), ("install",), ("install", ".", "extra"), ("install", ".")):
        assert run(consumer, "tide", *args).returncode == 2
    assert run(consumer, "tide", "install", "--help").returncode == 0
    assert "install" in run(consumer, "tide", "health").stderr
    assert run(consumer, "tide-generate", "--help").returncode == 0
    assert "install" in run(consumer, "tide-generate", "--batch", "takes.json").stderr
    assert not tool_data.exists()


@pytest.fixture
def installed(tool_data: Path, tmp_path: Path) -> Path:
    """Stage a CPU interpreter and serve.sh using the existing fake backend, offline."""
    install = tool_data / "tide/installs/test"
    venv.EnvBuilder().create(install / "venv")
    python = install / "venv/bin/python"
    sites = next((install / "venv/lib").glob("python*/site-packages"))
    (sites / "test-imports.pth").write_text(
        "\n".join(
            map(
                str,
                [
                    ROOT,
                    ROOT / "inference",
                    ROOT / "tests/sources",
                    *site.getsitepackages(),
                ],
            )
        )
        + "\n",
        encoding="utf-8",
    )
    (tool_data / "tide/current").symlink_to(install, target_is_directory=True)
    inference = tool_data / "tide-inference/venv"
    inference.parent.mkdir()
    inference.symlink_to(install / "venv", target_is_directory=True)
    checkout = tmp_path / "AI sound checkout"
    (install / "checkout").write_text(f"{checkout}\n", encoding="utf-8")
    (checkout / "inference").mkdir(parents=True)
    worker = checkout / "inference/fake_worker.py"
    worker.write_text(
        """\
import os
import sys
from pathlib import Path
from fakes import FakeBackend
from tide_inference import serve

assert Path(os.environ['PYTHONPATH']) == Path(__file__).resolve().parents[1]
if '--precision' in sys.argv:
    position = sys.argv.index('--precision')
    assert sys.argv[position + 1] == 'fp32'
    print('fake worker received fp32', flush=True)
    del sys.argv[position:position + 2]

def backend(model, revision, device, _models_dir):
    assert device == 'cuda'
    fake = FakeBackend(step_s=float(os.environ.get('FAKE_STEP_S', '0.01')))
    fake.model_id, fake.revision, fake.device = model, revision, device
    return fake

serve._backend = backend
print('fake worker starting', flush=True)
status = serve.main()
print('fake worker stopped', flush=True)
raise SystemExit(status)
""",
        encoding="utf-8",
    )
    serve = checkout / "inference/serve.sh"
    serve.write_text(
        f'#!/usr/bin/env bash\ncd -- "$(dirname -- "$0")"\nexec {shlex.quote(str(python))} -I fake_worker.py "$@"\n',
        encoding="utf-8",
    )
    serve.chmod(0o755)
    return install


def test_cpu_preserves_cli_arguments_and_exit_codes(
    consumer: Path, installed: Path
) -> None:
    failure = run(consumer, "tide", "validate", "--project", "missing audio")
    assert failure.returncode == 1
    assert json.loads(failure.stdout)["error"]["path"] == "palette.json#"
    unknown = run(consumer, "tide", "unknown")
    assert unknown.returncode == 2
    assert json.loads(unknown.stdout)["error"]["code"] == "UNKNOWN_OPERATION"
    (consumer / "audio draft").mkdir()
    output = run(
        consumer,
        "tide",
        "search",
        "--json",
        '{"project":"audio draft","query":"boot heel"}',
    )
    assert output.returncode == 0, output.stderr
    assert json.loads(output.stdout)["result"]["count"] == 0
    assert (consumer / "audio draft/.tide/index.sqlite3").is_file()


def batch(consumer: Path, *prompts: str) -> Path:
    path = consumer / "my takes.json"
    path.write_text(
        json.dumps(
            [
                {
                    "kind": "ingredient",
                    "seed": seed,
                    "prompt": prompt,
                    "duration_s": 0.5,
                    "tags": ["boot heel"],
                    "settings": {"steps": 5},
                }
                for seed, prompt in enumerate(prompts, start=7)
            ]
        ),
        encoding="utf-8",
    )
    return path


def test_batch_keeps_one_worker_and_preserves_partial_results(
    consumer: Path, tool_data: Path, installed: Path
) -> None:
    # A backend error should be reported alongside the successful first and last takes.
    batch_file = batch(consumer, "heel on stone", "boom", "toe on stone")
    result = run(
        consumer, "tide-generate", "--project", ".", "--batch", batch_file.name
    )
    assert result.returncode == 1, result.stderr
    assert result.stderr.count("fake worker starting") == 1
    assert result.stderr.count("fake worker stopped") == 1
    assert not list((tool_data / "tide-generate").iterdir())
    report = json.loads(result.stdout)
    assert report["ok"] is False and report["load_s"] > 0
    cold, failure, warm = report["takes"]
    assert failure["state"] == "failed" and failure["error"]["code"] == "CHECK_FAILED"
    assert cold["warm"] is False and warm["warm"] is True
    assert cold["source_id"] != warm["source_id"]
    for take in (cold, warm):
        assert take["state"] == "succeeded" and take["inference_s"] > 0
        assert take["peak_vram_mb"] is None
        assert Path(take["native_path"]).is_file()
        record: dict[str, Any] = json.loads(
            Path(take["record"]).read_text(encoding="utf-8")
        )
        assert record["tags"] == ["boot heel"]
        assert record["provenance"]["seed"] == take["seed"]
        assert record["provenance"]["rights"]["game"] == "unknown"
        assert record["provenance"]["rights"]["pack"] == "unknown"


def test_batch_rejects_bad_input_before_startup(
    consumer: Path, installed: Path
) -> None:
    batch_file = batch(consumer, "  ")
    result = run(
        consumer, "tide-generate", "--project", ".", "--batch", batch_file.name
    )
    assert result.returncode == 2
    assert "take 1" in result.stderr and "params.prompt" in result.stderr
    assert "fake worker starting" not in result.stderr


def test_batch_after_wheel_install_can_select_checkout(
    consumer: Path, installed: Path
) -> None:
    source = installed / "checkout"
    checkout = source.read_text(encoding="utf-8").strip()
    source.write_text("\n", encoding="utf-8")
    batch_file = batch(consumer, "heel on stone", "toe on stone")
    args = ("--project", ".", "--batch", batch_file.name)
    missing = run(consumer, "tide-generate", *args)
    assert missing.returncode == 2 and "pass --checkout" in missing.stderr
    bad_precision = run(consumer, "tide-generate", *args, "--precision", "half")
    assert bad_precision.returncode == 2 and "invalid choice" in bad_precision.stderr
    result = run(
        consumer, "tide-generate", *args, "--checkout", checkout, "--precision", "fp32"
    )
    assert result.returncode == 0, result.stderr
    assert "fake worker received fp32" in result.stderr
    report = json.loads(result.stdout)
    assert report["ok"] is True
    assert [take["state"] for take in report["takes"]] == ["succeeded", "succeeded"]


def test_batch_timeout_stops_worker(
    consumer: Path, tool_data: Path, installed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_STEP_S", "1")
    batch_file = batch(consumer, "heel on stone", "toe on stone")
    result = run(
        consumer,
        "tide-generate",
        "--project",
        ".",
        "--batch",
        batch_file.name,
        "--take-timeout",
        "2",
    )
    assert result.returncode == 1, result.stderr
    assert "fake worker stopped" in result.stderr
    assert not list((tool_data / "tide-generate").iterdir())
    takes = json.loads(result.stdout)["takes"]
    assert len(takes) == 1 and takes[0]["state"] == "timed_out"
    assert not list((consumer / "sources").glob("*.wav"))
