"""Schedule acceptance operations, verify their artifacts and isolate step failures."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tide.common import sha256_file
from tide.release import verify_export

from . import ac6, engine, exports, hashes, mcpclient
from .workdir import copy_project

Doc = dict[str, Any]
ROOT = Path(__file__).resolve().parents[2]
TARGETS = {
    "build_cue": "cue:gate_chime",
    "build_family": "event:footstep",
    "build_scene": "scene:replay",
}
USES = ("game", "pack")
STEPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "health": ("AC1", ()),
    "validate": ("AC2", ()),
    **{name: ("AC1", ()) for name in TARGETS},
    "audition": ("AC6", ("build_scene",)),
    "export_game": ("AC7", ("build_scene",)),
    "export_pack": ("AC7", ("build_scene",)),
    "check": ("AC7", ("export_game", "export_pack", "audition")),
    "rights_demo": ("AC7", ("build_scene",)),
    "parity": ("AC1", ()),
    "worker_offline": (
        "AC3",
        ("build_cue", "build_scene", "export_game", "export_pack"),
    ),
    "godot": ("AC5", ("export_game",)),
    "gpu": ("AC3", ("health",)),
    "music": ("AC4", ()),
}


class Unavailable(Exception):
    """An acceptance criterion lacks prerequisites or external evidence."""


@dataclass
class Step:
    project: str
    out: Path
    work: Path
    cli: list[str]
    row: Doc
    env: dict[str, str]

    @property
    def observed(self) -> Doc:
        return self.row["observed"]

    def process(self, argv: list[str], success: bool = True) -> str:
        command = shlex.join(argv)
        self.row["command"] = (self.row["command"] + "\n" + command).strip()

        with (self.out / "logs" / (self.row["id"] + ".log")).open(
            "a", encoding="utf-8"
        ) as log:
            result = subprocess.run(
                argv,
                cwd=ROOT,
                check=False,
                env=self.env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=log,
                encoding="utf-8",
                timeout=300,
            )
        if (result.returncode == 0) != success:
            raise ValueError(
                f"unexpected exit {result.returncode}: {result.stdout[:1000]} (see {log.name})"
            )
        return result.stdout

    def invoke(self, op: str, args: Doc, success: bool = True) -> Doc:
        stdout = self.process(
            [*self.cli, op, "--json", json.dumps(args)], success=success
        )
        return mcpclient.envelope(json.loads(stdout), op, success)

    def artifact(self, path: Path) -> None:
        if not path.is_file():
            raise FileNotFoundError(path)
        self.row["artifacts"].append(path.resolve().relative_to(self.out).as_posix())

    def proof(self, key: str, result: Doc) -> None:
        self.observed[key] = result
        if result["status"] != "verified":
            failures = [item["name"] for item in result["checks"] if not item["ok"]]
            raise ValueError(f"{key} failed: {failures}")

    def bank(self, key: str, bank: Path) -> None:
        self.artifact(bank)
        self.proof(key + "_hashes", hashes.verify_bank_hashes(bank))
        self.observed[key + "_sha256"] = sha256_file(bank)

    def build(self, name: str, root: Path) -> Path:
        target = TARGETS[name]
        out = root / name
        result = self.invoke(
            "build", {"project": self.project, "out": str(out), "target": target}
        )["result"]
        self.observed[name] = result
        bank = out / "bank/bank.json"
        if Path(result["bank"]) != bank or result["target"] != target:
            raise ValueError(f"expected {target} at {bank}")
        self.bank(name, bank)
        self.artifact(Path(result["build"]))
        document = json.loads(bank.read_text(encoding="utf-8"))
        for asset in document["assets"].values():
            self.artifact(bank.parent / asset["path"])
        for scene in document["scenes"].values():
            self.artifact(bank.parent / scene["trace"])
        return bank

    def audition(self, root: Path, bank: Path) -> None:
        self.observed["audition"] = self.invoke(
            "audition", {"bank": str(bank), "out": str(root)}
        )["result"]
        review = root / "review/review.json"
        self.artifact(review)
        self.proof("ac6", ac6.prove(review))
        for path in sorted(review.parent.rglob("*")):
            if path.is_file() and path != review:
                self.artifact(path)

    def export(self, root: Path, bank: Path, use: str) -> Path:
        result = self.invoke(
            "export", {"bank": str(bank), "out": str(root), "use": use}
        )["result"]
        self.observed[use] = result
        exported = root / "exports" / use / "bank.json"
        if Path(result["bank"]) != exported:
            raise ValueError(f"expected export at {exported}")
        self.bank(use, exported)
        self.artifact(exported.with_name("rights.json"))
        self.artifact(exported.with_name("provenance.json"))
        verified = verify_export(exported, use)
        self.observed[use + "_verification"] = verified
        if verified["valid"] is not True:
            raise ValueError(f"invalid {use} export")
        return exported

    def check(self, root: Path, bank: Path) -> None:
        for use in (*USES, "review"):
            out = root / "checks" / use
            args: Doc = {"out": str(out), "review": str(root / "review/review.json")}
            if use == "review":
                args["bank"] = str(bank)
            else:
                args.update(bank=str(root / "exports" / use / "bank.json"), use=use)
            result = self.invoke("check", args)["result"]
            self.observed[use] = result
            self.artifact(Path(result["report"]))
            if result["passed"] is not True:
                raise ValueError(f"{use} check failed: {result}")
            for path in sorted(out.rglob("*")):
                if path.is_file() and path != Path(result["report"]):
                    self.artifact(path)

    def music(self) -> None:
        script = ROOT / "tests/music/ac4_evidence.py"
        if not script.is_file():
            raise Unavailable(f"missing {script.relative_to(ROOT)}")
        self.env["PYTHONPATH"] = str(ROOT)
        output = self.process([sys.executable, str(script.relative_to(ROOT))])
        lines = [line for line in output.splitlines() if line.strip()]
        failed = [line for line in lines if not line.startswith("PASS")]
        self.observed["checks"] = len(lines)
        self.observed["failed"] = failed
        if not lines or failed:
            raise ValueError(f"AC4 replay checks failed: {failed or 'no output'}")

    def offline(self) -> None:
        root = self.work / "offline"
        runtime = root / "runtime"
        runtime.mkdir(parents=True, mode=0o700)
        self.project = copy_project(self.project, root / "project")
        self.env = {
            k: v for k, v in self.env.items() if not k.startswith("TIDE_WORKER")
        }
        self.env["XDG_RUNTIME_DIR"] = str(runtime)
        worker = self.invoke("health", {})["result"]["worker"]
        self.observed["worker"] = worker
        if worker["available"] is not False:
            raise ValueError("offline run found an active worker")
        cue = self.build("build_cue", root)
        scene = self.build("build_scene", root)
        self.audition(scene.parents[1], scene)
        banks = [
            cue,
            scene,
            *(self.export(scene.parents[1], scene, use) for use in USES),
        ]
        for bank in banks:
            main = self.work / bank.relative_to(root)
            if _assets(bank) != _assets(main):
                raise ValueError(f"offline assets differ from {main}")
        self.observed["matching_banks"] = len(banks)

    def godot(self, bank: Path, command: str | None) -> None:
        out = self.work / "godot"
        out.mkdir()
        if command:
            argv = [
                arg.replace("{bank}", str(bank)).replace("{out}", str(out))
                for arg in shlex.split(command)
            ]
        elif (godot := os.environ.get("GODOT") or shutil.which("godot")) and (
            ROOT / "godot"
        ).is_dir():
            argv = [
                godot,
                "--headless",
                "--audio-driver",
                "Dummy",
                "--path",
                "godot",
                "-s",
                "res://driver/stress_driver.gd",
                "--",
                "--case",
                "all",
            ]
        else:
            raise Unavailable("Godot executable or project unavailable")
        for key, value in (("bank", bank), ("out", out)):
            if "{" + key + "}" not in (command or ""):
                argv.extend(["--" + key, str(value)])
        xdg = self.work / "xdg"
        for key, name in (
            ("CACHE", "c"),
            ("CONFIG", "f"),
            ("DATA", "d"),
            ("STATE", "s"),
        ):
            self.env[f"XDG_{key}_HOME"] = str(xdg / name)
        if not command:
            self.process([argv[0], "--headless", "--path", "godot", "--import"])
        self.process(argv)
        report = out / "engine.json"
        if not report.is_file():
            raise Unavailable(f"missing {report}")
        self.artifact(report)
        self.proof("engine", engine.verify(report, bank))

    def execute(self, previous: dict[str, Doc], godot_command: str | None) -> None:
        name = self.row["id"]
        root = self.work / "build_scene"
        bank = root / "bank/bank.json"
        if name in TARGETS or name in (
            "audition",
            "check",
            "export_game",
            "export_pack",
        ):
            self.row["target"] = TARGETS.get(name, TARGETS["build_scene"])
        if name == "health":
            self.observed.update(self.invoke("health", {})["result"])
            if self.observed["cpu_ok"] is not True or not isinstance(
                self.observed["worker"], dict
            ):
                raise ValueError("CPU unavailable or worker probe missing")
        elif name == "validate":
            self.observed.update(
                self.invoke("validate", {"project": self.project})["result"]
            )
            self.observed["bad_input"] = self.invoke("validate", {}, False)["error"]
            if self.observed["valid"] is not True:
                raise ValueError("project validation failed")
        elif name in TARGETS:
            self.build(name, self.work)
        elif name == "audition":
            self.audition(root, bank)
        elif name.startswith("export_"):
            self.export(root, bank, name.removeprefix("export_"))
        elif name == "check":
            self.check(root, bank)
        elif name == "rights_demo":
            self.row["command"] = "scripts.evidence.exports.demonstrate"
            self.proof("rights_demo", exports.demonstrate(bank, self.work / "rights"))
        elif name == "parity":
            argv = [*self.cli, "mcp"]
            self.row["command"] = shlex.join(argv)
            self.observed.update(
                mcpclient.compare(
                    self.work / "parity",
                    self.project,
                    TARGETS["build_cue"],
                    self.invoke,
                    argv,
                    ROOT,
                    self.out / "logs/parity.log",
                )
            )
        elif name == "worker_offline":
            self.offline()
        elif name == "godot":
            self.godot(root / "exports/game/bank.json", godot_command)
        elif name == "gpu":
            worker = previous["health"]["observed"]["worker"]
            self.observed["worker"] = worker
            if not (
                worker.get("available")
                and worker.get("model")
                and worker.get("generation_evidence")
            ):
                raise Unavailable(
                    worker.get("reason") or "no real model generation evidence"
                )
        elif name == "music":
            self.music()
        else:
            raise ValueError(name)
        if "target" in self.row:
            self.row["deliverable"] = True


def _assets(bank: Path) -> dict[str, str]:
    assets = json.loads(bank.read_text(encoding="utf-8"))["assets"]
    return {name: asset["sha256"] for name, asset in assets.items()}


def run(
    project: Path,
    out: Path,
    cli: list[str],
    only: list[str] | None,
    godot_command: str | None,
) -> Doc:
    """Record a fresh set of artifacts without touching previous runs or authoring files."""
    selected = set(only or STEPS)
    for name, (_, deps) in reversed(STEPS.items()):
        if name in selected:
            selected.update(deps)
    logs = out / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=out, prefix="run-"))
    project = copy_project(project, work / "project")
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    rows: dict[str, Doc] = {}
    for name, (ac, deps) in STEPS.items():
        if name not in selected:
            continue
        start = time.monotonic()
        row: Doc = {
            "id": name,
            "ac": ac,
            "command": "",
            "observed": {},
            "artifacts": [],
        }
        rows[name] = row
        try:
            (logs / (name + ".log")).write_text("", encoding="utf-8")
            for dep in deps:
                if rows[dep]["status"] != "verified":
                    raise Unavailable(f"blocked by {dep}")
            Step(str(project), out, work, cli, row, dict(os.environ)).execute(
                rows, godot_command
            )
            row["status"] = "verified"
        except Unavailable as exc:
            row.update(status="OPEN", reason=str(exc))
        except Exception as exc:  # noqa: BLE001 -- isolate each acceptance step and log its traceback
            with (logs / (name + ".log")).open("a", encoding="utf-8") as log:
                traceback.print_exc(file=log)
            row.update(status="failed", reason=f"{type(exc).__name__}: {exc}")
        row["seconds"] = round(time.monotonic() - start, 4)
    evidence = {
        "version": 1,
        "git_head": head.stdout.strip() or "unknown",
        "command": shlex.join([sys.executable, *sys.argv]),
        "steps": list(rows.values()),
        "open": [name for name, row in rows.items() if row["status"] == "OPEN"],
    }
    (out / "evidence.json").write_text(
        json.dumps(evidence, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    return evidence
