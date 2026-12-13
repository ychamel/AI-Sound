"""Fixed retrieval expectations alongside descriptive corpus-wide metrics."""

import json
from pathlib import Path

import pytest
from fixtures.corpus import baseline, build, queries, score


@pytest.mark.parametrize("sparse", [False, True])
def test_retrieval(tmp_path: Path, sparse: bool) -> None:
    project = tmp_path / "library"
    ids = build(project, sparse=sparse)
    assert len(set(ids.values())) == len(ids)
    results = baseline(project, ids)
    print(
        json.dumps(
            {"sparse": sparse, **{mode: score(rows) for mode, rows in results.items()}}
        )
    )
    by_query = {q["text"]: i for i, q in enumerate(queries())}
    assert "bell1" in results["text"][by_query["bright metal chime"]][:3]
    assert "sea1" in results["tags"][by_query["low sea rumble"]][:3]
    assert "step1" in results["tags"][by_query["wet footstep"]][:3]
    neighbours = results["descriptor"][by_query["bright metal chime"]]
    assert neighbours.index("bell1") < neighbours.index("sea1")
    assert "bell0" not in neighbours


def test_missing_hits_score_zero() -> None:
    rankings: list[list[str]] = [[] for _ in queries()]
    rankings[0] = ["sea1", "bell1"]
    assert score(rankings) == {
        "P@3": pytest.approx(1 / (3 * len(rankings))),
        "MRR": 0.5 / len(rankings),
    }
