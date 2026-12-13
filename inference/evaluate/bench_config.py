"""Validated sparse generation matrix for the offline Stable Audio benchmark."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tide_inference.catalog import PRECISIONS, ModelEntry, catalog

from tide.worker.protocol import MAX_SEED

SAMPLERS = ("euler", "pingpong", "dpmpp", "rk4")
KINDS = ("ingredient", "texture", "music")


@dataclass(frozen=True)
class Prompt:
    kind: str
    text: str
    reference: str


@dataclass(frozen=True)
class Take:
    case: str
    prompt_id: str
    prompt: Prompt
    precision: str
    seed: int
    duration_s: float
    steps: int
    cfg: float
    sampler: str
    init_case: str | None
    init_noise_level: float | None

    @property
    def id(self) -> str:
        return f"{self.case}-{self.seed}"


@dataclass(frozen=True)
class Matrix:
    entry: ModelEntry
    config: dict[str, Any]
    takes: list[Take]


def _object(value: Any, label: str, allowed: set[str] | None = None) -> dict[str, Any]:
    if not isinstance(value, dict) or (allowed is not None and value.keys() - allowed):
        raise ValueError(f"{label} must be an object with supported fields")
    return value


def _number(value: Any, label: str, low: float, high: float, *, integer: bool = False):
    kinds = (int,) if integer else (int, float)
    if type(value) not in kinds or not low <= value <= high:
        raise ValueError(f"{label} must be between {low} and {high}")
    return value


def _choices(value: Any, label: str, options: tuple[str, ...]) -> list[str]:
    if not isinstance(value, list) or not value or not all(v in options for v in value):
        raise ValueError(f"{label} must be a nonempty list from {options}")
    return value


def load_matrix(path: Path) -> Matrix:
    """Expand the case/seed/precision rows, including validated earlier init takes."""
    config = _object(
        json.loads(path.read_text(encoding="utf-8")),
        "config",
        {"model", "prompts", "defaults", "cases"},
    )
    entries = catalog()
    model_id = config.get("model")
    if not isinstance(model_id, str) or model_id not in entries:
        raise ValueError("model must be a catalog id")
    entry = entries[model_id]
    prompts = {}
    for name, value in _object(config.get("prompts"), "prompts").items():
        p = _object(value, f"prompts.{name}", {"kind", "text", "reference"})
        if p.get("kind") not in KINDS or not all(
            isinstance(p.get(key), str) and p[key].strip()
            for key in ("text", "reference")
        ):
            raise ValueError(f"prompts.{name} needs a kind, text and reference")
        prompts[name] = Prompt(p["kind"], p["text"], p["reference"])

    fields = {"duration_s", "steps", "cfg", "sampler", "seeds", "precisions"}
    defaults = _object(config.get("defaults", {}), "defaults", fields)
    takes: list[Take] = []
    earlier: set[tuple[str, str, int]] = set()
    cases = _object(config.get("cases"), "cases")
    if not cases:
        raise ValueError("Include at least one case")
    for name, value in cases.items():
        c = {
            **defaults,
            **_object(
                value,
                f"cases.{name}",
                fields | {"prompt", "init_case", "init_noise_level"},
            ),
        }
        prompt_id = c.get("prompt")
        if not isinstance(prompt_id, str) or prompt_id not in prompts:
            raise ValueError(f"{name}.prompt must name a configured prompt")
        if not name or not all(
            ch.isascii() and (ch.isalnum() or ch == "-") for ch in name
        ):
            raise ValueError(f"Invalid case name {name!r}")
        duration = _number(
            c.get("duration_s"), f"{name}.duration_s", 0.25, entry.max_duration_s
        )
        steps = _number(
            c.get("steps", entry.default_steps), f"{name}.steps", 1, 200, integer=True
        )
        cfg = _number(c.get("cfg", entry.default_cfg), f"{name}.cfg", 0, 20)
        sampler = c.get("sampler", entry.default_sampler)
        if sampler not in SAMPLERS:
            raise ValueError(f"{name}.sampler must be one of {SAMPLERS}")
        seeds = c.get("seeds")
        if not isinstance(seeds, list) or not seeds:
            raise ValueError(f"{name}.seeds must be a nonempty list")
        seed_values = [
            _number(seed, f"{name}.seeds", 0, MAX_SEED, integer=True) for seed in seeds
        ]
        precisions = _choices(c.get("precisions"), f"{name}.precisions", PRECISIONS)
        init_case = c.get("init_case")
        noise = None
        if init_case is not None:
            if not isinstance(init_case, str):
                raise ValueError(f"{name}.init_case must be a case name")
            noise = _number(
                c.get("init_noise_level", 1), f"{name}.init_noise_level", 0, 1
            )
        elif "init_noise_level" in c:
            raise ValueError(f"{name}.init_noise_level requires an init_case")
        for precision in precisions:
            for seed in seed_values:
                if (name, precision, seed) in earlier:
                    raise ValueError(f"{name} duplicates {precision} seed {seed}")
                if (
                    init_case is not None
                    and (init_case, precision, seed) not in earlier
                ):
                    raise ValueError(
                        f"{name}.init_case must precede it with {precision} seed {seed}"
                    )
                takes.append(
                    Take(
                        name,
                        prompt_id,
                        prompts[prompt_id],
                        precision,
                        seed,
                        duration,
                        steps,
                        cfg,
                        sampler,
                        init_case,
                        noise,
                    )
                )
                earlier.add((name, precision, seed))
    return Matrix(entry, config, takes)
