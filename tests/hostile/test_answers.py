"""Section 4 boundaries and the two different limits in section 7."""

import json
from pathlib import Path

import pytest

from .support import CALIBRATED, EXAMPLES, PHOTO, ROOT, Document, captured_command, changed, command, encoded


def same_names() -> bytes:
    return encoded({
        "version": 1, "unit": "ms", "query": ["A", "a"], "sync": [],
        "clocks": [{"id": "A", "correction": [0, 0]}, {"id": "a", "correction": [1, 1]}],
        "observations": [
            {"id": name, "event": name, "clock": name, "reading": 7, "error": 0} for name in ("A", "a")
        ],
    })


def two_sightings() -> bytes:
    race = json.loads((EXAMPLES / "one_clock.json").read_bytes())
    race["clocks"][0]["correction"] = [-3, 3]
    race["observations"][1]["reading"] = 10003
    race["observations"].append({**race["observations"][0], "id": "o3", "reading": 10001})
    return encoded(race)


def independent_clocks() -> bytes:
    race = json.loads((EXAMPLES / "shared_flash.json").read_bytes())
    race["observations"] = race["observations"][:2]
    return encoded(race)


@pytest.mark.parametrize(
    ("data", "verdict", "gap", "lead", "possible"),
    [
        pytest.param(same_names(), "A_PROVEN", [1, 1], 0, ["A"], id="A-05"),
        pytest.param(two_sightings(), "A_PROVEN", [1, 4], None, ["A"], id="A-06"),
        pytest.param((EXAMPLES / "exact_tie.json").read_bytes(), "TIE_PROVEN", [0, 0], 0, ["TIE"], id="A-07"),
        pytest.param(changed(PHOTO, [-3, 3], "sync", 0, "range"), "A_OR_TIE", [0, 10], 5,
                     ["A", "TIE"], id="A-08"),
        pytest.param(changed(CALIBRATED, ["B", "A"], "query"), "B_PROVEN", [-9, -1], -5, ["B"], id="A-09"),
        pytest.param(independent_clocks(), "UNDECIDED", [-97, 107], 5, ["A", "TIE", "B"], id="A-10"),
        pytest.param((EXAMPLES / "shared_flash.json").read_bytes(), "A_PROVEN", [1, 5], 5, ["A"], id="A-11"),
        pytest.param((EXAMPLES / "contradiction.json").read_bytes(), "INCONSISTENT", None, 5, [], id="A-12"),
    ],
)
def test_gap_and_lead(
    data: bytes, verdict: str, gap: list[int] | None, lead: int | None, possible: list[str]
) -> None:
    answer = command("audit", "-", data=data).answer(3 if verdict == "INCONSISTENT" else 0)
    assert [answer["a"], answer["b"]] == json.loads(data)["query"]
    assert (answer["verdict"], answer["gap"]) == (verdict, gap)
    assert (answer["recorded_lead"], answer["possible"]) == (lead, possible)
    assert answer["certificate"]["verdict"] == verdict


@pytest.mark.parametrize(("assumption", "verdict", "gap"), [
    pytest.param("s1=3", "B_OR_TIE", [-10, 0], id="A-13"),
])
def test_reversed_zero_bound(assumption: str, verdict: str, gap: list[int]) -> None:
    data = changed(PHOTO, ["B", "A"], "query")
    answer = command("audit", "-", "--assume", assumption, data=data).answer()
    assert answer["assume"] == {"sync": "s1", "k": 3}
    assert (answer["verdict"], answer["gap"]) == (verdict, gap)
    assert (answer["recorded_lead"], answer["possible"]) == (-5, ["TIE", "B"])


@pytest.mark.parametrize(("race", "result"), [
    pytest.param(EXAMPLES / "contradiction.json", "VERIFIED", id="A-14"),
])
def test_conflict_verified(race: Path, result: str) -> None:
    proof = ROOT / "tests" / "adapters" / "contradiction.certificate.json"
    answer = command("verify", race, proof).answer()
    assert (answer["result"], answer["verdict"], answer["reason"]) == (result, "INCONSISTENT", None)


def offset_clocks() -> bytes:
    race = json.loads(PHOTO.read_bytes())
    race["clocks"][0]["correction"] = [0, 0]
    race["clocks"][1]["correction"] = [-6, -3]
    race["observations"][1]["reading"] = 10007
    return encoded(race)


def other_conflict() -> bytes:
    race = json.loads(PHOTO.read_bytes())
    race["sync"].append({**race["sync"][0], "id": "fixed", "range": [10, 12]})
    return encoded(race)


def check_evidence(data: bytes, proof: Document, k: int, path: Path) -> None:
    path.write_bytes(encoded(proof))
    checked = command("verify", "-", path, "--assume", f"s1={k}", data=data).answer()
    assert checked["result"] == "VERIFIED" and checked["assume"] == {"sync": "s1", "k": k}


K = 2_000_000_000_000


@pytest.mark.parametrize(("winner", "verdict"), [pytest.param("X" * 64, "A_PROVEN", id="A-19")])
def test_winner_alias_is_unambiguous(winner: str, verdict: str) -> None:
    race = json.loads(CALIBRATED.read_bytes())
    race["query"] = [winner, "A"]
    for observation, event in zip(race["observations"], race["query"]):
        observation["event"] = event
    reply = captured_command(["audit", "-"], encoded(race))
    assert reply.code == 0 and not reply.err
    lines = reply.out.splitlines()
    assert lines[0].startswith(f"{verdict}  {winner} won")
    assert lines[1].startswith("    ") and lines[1].endswith(".")
    assert lines[2:4] == [f"  #A = {winner}", "  #B = A"]
    assert "T(#A) - T(#B) <= -1" in reply.out


@pytest.mark.parametrize(
    ("k", "verdict", "gap"),
    [
        pytest.param(0, "A_PROVEN", [3, 7], id="A-20"),
        pytest.param(K, "UNDECIDED", [-1, 11], id="A-21"),
    ],
)
def test_assume_accepts_limits(k: int, verdict: str, gap: list[int]) -> None:
    answer = command("audit", PHOTO, "--assume", f"s1={k}").answer()
    assert answer["assume"] == {"sync": "s1", "k": k}
    assert (answer["verdict"], answer["gap"]) == (verdict, gap)


@pytest.mark.parametrize(
    ("data", "result", "winner", "minimum", "cutoff", "certificate_k"),
    [
        pytest.param(changed(PHOTO, "left", "observations", 1, "clock"),
                     "ALWAYS", "A", 0, None, K, id="A-15"),
        pytest.param(offset_clocks(), "AT_MOST", "A", 3, 4, 4, id="A-16"),
        pytest.param(changed(PHOTO, 10001, "observations", 1, "reading"),
                     "NEVER", None, 0, None, 0, id="A-17"),
        pytest.param(other_conflict(), "INCONSISTENT", None, None, None, K, id="A-18"),
    ],
)
def test_threshold_evidence(
    data: bytes, result: str, winner: str | None, minimum: int | None,
    cutoff: int | None, certificate_k: int, tmp_path: Path,
) -> None:
    reply = command("threshold", "-", "--sync", "s1", data=data)
    answer = reply.answer(3 if result == "INCONSISTENT" else 0)
    assert (answer["result"], answer["winner"], answer["k"]) == (result, winner, cutoff)
    assert (answer["smallest_consistent_k"], answer["certificate_k"]) == (minimum, certificate_k)
    check_evidence(data, answer["certificate"], certificate_k, tmp_path / "proof")
    if minimum:
        assert answer["conflict_below"]["verdict"] == "INCONSISTENT"
        check_evidence(data, answer["conflict_below"], minimum - 1, tmp_path / "conflict")
    else:
        assert answer["conflict_below"] is None
    if cutoff is None:
        assert answer["counterexample"] is None
    else:
        counter = answer["counterexample"]
        assert (counter["k"], counter["gap"]) == (cutoff + 1, 0)
        times = counter["scenario"]["times"]
        assert times["A"] == times["B"]
