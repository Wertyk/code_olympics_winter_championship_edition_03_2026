"""Section 3.1 through the CLI, including process startup in each time budget."""

from pathlib import Path

import pytest

from .support import CALIBRATED, PHOTO, PROOF, Document, changed, command, encoded

RACE_BYTES = 65_536
PROOF_BYTES = 262_144
LIMIT = 1_000_000_000_000
LEFT = "0" + "L" * 63


def full_race() -> Document:
    # Each extra event can occur at zero for any correction of the left clock.
    observations = [
        {"id": "a", "event": "A", "clock": LEFT, "reading": -LIMIT, "error": 0},
        {"id": "b", "event": "B", "clock": "R", "reading": LIMIT, "error": 0},
    ]
    for i in range(251):
        observations.append(
            {"id": f"o{i}", "event": f"e{i % 60}", "clock": LEFT, "reading": 0, "error": LIMIT}
        )
    return {
        "version": 1,
        "unit": "ms",
        "clocks": [{"id": name, "correction": [-LIMIT, LIMIT]} for name in (LEFT, "R")],
        "observations": observations,
        "sync": [{"id": "s", "from": LEFT, "to": "R", "range": [-LIMIT, LIMIT]}],
        "query": ["A", "B"],
    }


def scenario(left: int) -> Document:
    times = {f"e{i}": 0 for i in range(60)}
    return {"corrections": {LEFT: left, "R": 0}, "times": {**times, "A": left - LIMIT, "B": LIMIT}}


def full_proof() -> Document:
    # The gap is 2 * LIMIT + C(R) - C(left). Each trip back over exact observation a costs zero.
    a_lower = {"kind": "observation", "id": "a", "side": "lower"}
    a_upper = {"kind": "observation", "id": "a", "side": "upper"}
    lower = [
        {"kind": "observation", "id": "b", "side": "lower"},
        {"kind": "sync", "id": "s", "side": "lower"},
        a_upper,
    ]
    upper = [a_lower, a_upper] * 2_500 + [
        a_lower,
        {"kind": "sync", "id": "s", "side": "upper"},
        {"kind": "observation", "id": "b", "side": "upper"},
    ]
    return {
        "version": 1, "query": ["A", "B"], "verdict": "A_PROVEN", "gap": [LIMIT, 3 * LIMIT],
        "chains": {"lower": lower, "upper": upper},
        "scenarios": {"lower": scenario(LIMIT), "upper": scenario(-LIMIT), "tie": None},
    }


def padded(document: Document, size: int) -> bytes:
    data = encoded(document).ljust(size)
    assert len(data) == size
    return data


@pytest.mark.parametrize(("operation", "expected"), [
    pytest.param("audit", "A_PROVEN", id="H-01"),
    pytest.param("verify", "VERIFIED", id="H-02"),
    pytest.param("threshold", "AT_MOST", id="H-03"),
])
def test_within_budget(operation: str, expected: str, tmp_path: Path) -> None:
    race = full_race()
    assert len(race["clocks"]) + len({o["event"] for o in race["observations"]}) == 64
    assert sum(len(race[key]) for key in ("clocks", "observations", "sync")) == 256
    path = tmp_path / "race.json"
    path.write_bytes(padded(race, RACE_BYTES))
    if operation == "verify":
        proof = tmp_path / "proof.json"
        proof.write_bytes(padded(full_proof(), PROOF_BYTES))
        answer = command("verify", path, proof, timed=True).answer()
        assert (answer["result"], answer["verdict"], answer["reason"]) == (expected, "A_PROVEN", None)
    elif operation == "audit":
        answer = command("audit", path, timed=True).answer()
        assert answer["verdict"] == expected and answer["gap"] == [LIMIT, 3 * LIMIT]
        assert answer["recorded_lead"] == 2 * LIMIT
    else:
        answer = command("threshold", path, "--sync", "s", timed=True).answer()
        assert (answer["result"], answer["winner"], answer["k"]) == (expected, "A", 2 * LIMIT - 1)
        assert answer["smallest_consistent_k"] == 0
        assert answer["certificate"]["gap"] == [1, 4 * LIMIT - 1]
        counter = answer["counterexample"]
        assert (counter["k"], counter["gap"]) == (2 * LIMIT, 0)


@pytest.mark.parametrize(("kind", "error"), [
    pytest.param("race", "E_TOO_LARGE", id="H-04"), pytest.param("proof", "E_TOO_LARGE", id="H-05"),
])
def test_one_byte_over(kind: str, error: str) -> None:
    if kind == "race":
        args = ("audit", "-")
        data = padded(full_race(), RACE_BYTES + 1)
    else:
        args = ("verify", str(CALIBRATED), "-")
        data = PROOF.read_bytes().ljust(PROOF_BYTES + 1)
    command(*args, data=data).error(error)
    # Leave bytes available beyond the permitted lookahead.
    command(*args, data=data + b" " * 1_000_000).error(error)


@pytest.mark.parametrize(("extra", "error"), [
    pytest.param("event", "E_LIMIT", id="H-06"), pytest.param("sync", "E_LIMIT", id="H-07"),
])
def test_one_over_count(extra: str, error: str) -> None:
    race = full_race()
    if extra == "event":
        race["observations"][-1]["event"] = "new"
    else:
        race["sync"].append({**race["sync"][0], "id": "extra"})
    command("audit", "-", data=encoded(race)).error(error)


@pytest.mark.parametrize(
    ("data", "error"),
    [
        pytest.param(changed(PHOTO, "a" * 65, "observations", 0, "id"), "E_ID", id="H-08"),
        pytest.param(changed(PHOTO, [[[[[[[0]]]]]]], "extra"), "E_FIELD", id="H-10"),
        pytest.param(changed(PHOTO, [[[[[[[[0]]]]]]]], "extra"), "E_DEPTH", id="H-11"),
    ],
)
def test_race_limit_error(data: bytes, error: str) -> None:
    command("audit", "-", data=data).error(error)


@pytest.mark.parametrize(
    ("upper", "expected"),
    [
        pytest.param(10_000_000_000_000, "R_CHAIN_WEIGHT", id="H-12"),
        pytest.param(10_000_000_000_001, "E_RANGE", id="H-13"),
    ],
)
def test_proof_number_limit(upper: int, expected: str, tmp_path: Path) -> None:
    race = tmp_path / "race.json"
    race.write_bytes(padded(full_race(), RACE_BYTES))
    proof = full_proof()
    proof["gap"][1] = upper
    reply = command("verify", race, "-", data=padded(proof, PROOF_BYTES), timed=True)
    if expected == "E_RANGE":
        reply.error(expected)
    else:
        answer = reply.answer(4)
        assert (answer["result"], answer["reason"]) == ("REJECTED", expected)


@pytest.mark.parametrize(
    ("data", "error"),
    [
        pytest.param(b"[" * 30_000 + b"]" * 30_000, "E_DEPTH", id="H-14"),
        pytest.param(b'{"version":' + b"9" * 1_000_000 + b"}", "E_TOO_LARGE", id="H-15"),
        pytest.param(b"{" + b'"k":0,' * 10_000 + b'"k":1}', "E_DUPLICATE_KEY", id="H-16"),
        pytest.param(b'{"version":"' + br'\"[' * 21_000 + b'"}', "E_TYPE", id="H-17"),
    ],
)
def test_rejection_time(data: bytes, error: str) -> None:
    command("audit", "-", data=data, timed=True).error(error)
    command("threshold", "-", "--sync", "s1", data=data, timed=True).error(error)
    command("verify", "-", PROOF, data=data, timed=True).error(error)
    command("verify", CALIBRATED, "-", data=data, timed=True).error(error)
