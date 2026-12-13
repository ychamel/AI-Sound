"""Select only the score dependencies used to render one stem."""

from tide.common import digest
from tide.core.cache import RENDERER_REV
from tide.core.ports import Doc


def stem_inputs(score: Doc, name: str) -> Doc:
    stem = score["stems"][name]
    inputs = {
        key: score[key]
        for key in (
            "seed",
            "tempo",
            "meter",
            "ppq",
            "harmony",
            "length_ticks",
            "sections",
        )
    }
    for group in ("instrument", "motif"):
        inputs[group + "s"] = {
            part[group]: score[group + "s"][part[group]] for part in stem["parts"]
        }
    return dict(inputs, stem_id=name, stem=stem)


def stem_sources(inputs: Doc) -> list[str]:
    records = [*inputs["instruments"].values(), *inputs["stem"]["performances"]]
    return sorted({item["source_id"] for item in records if "source_id" in item})


def render_key(stage: str, inputs: Doc, sources: list[str], records: Doc) -> str:
    return digest(
        {
            "r": RENDERER_REV,
            stage: inputs,
            "src": {sid: digest(records[sid]) for sid in sources},
        }
    )
