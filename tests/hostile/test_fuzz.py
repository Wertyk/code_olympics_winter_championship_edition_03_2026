"""Reproducible CLI fuzzing of text, syntax and individual fields of valid documents."""

import json
from pathlib import Path
from random import Random
from typing import Any

import pytest

from finishproof.adapters.certificate_json import certificate_from_bytes
from tests.evidence import assert_evidence
from tests.oracle.test_verifier_against_oracle import confirmed
from tests.strategies import draw_race, race_from_file

from .support import CALIBRATED, CONFLICT, EXAMPLES, PROOF, Document, Reply, command, encoded


def random_text(rng: Random) -> bytes:
    alphabet = '[]{}\\":,-.0123456789truefalsenull \t\n' + "\0\x1b\u2603\U0001f600"
    length = rng.randrange(512)
    if rng.randrange(3) == 0:
        return rng.randbytes(length)
    return "".join(rng.choice(alphabet) for _ in range(length)).encode("utf-8")


def damaged(document: Document, rng: Random, index: int) -> bytes:
    data = encoded(document)
    if index % 4 == 0:
        return data[:rng.randrange(len(data))]
    if index % 4 == 1:
        start = rng.randrange(len(data))
        return data[:start] + random_text(rng) + data[start + 1:]

    # Keep the JSON intact often enough to reach the race rules and the verifier.
    parent: Any = document
    while True:
        key = rng.choice(list(parent) if isinstance(parent, dict) else range(len(parent)))
        child = parent[key]
        if not isinstance(child, (dict, list)) or not child or rng.randrange(5) == 0:
            break
        parent = child
    if index % 4 == 2:
        del parent[key]
    elif type(child) is int:
        parent[key] += rng.choice((-1, 1, 10**13))
    elif isinstance(child, str):
        parent[key] = child + "X"
    else:
        parent[key] = {} if child is None else None
    return encoded(document)


def check_certificate(race: Path, data: bytes) -> Reply:
    reply = command("verify", race, "-", data=data)
    if reply.code == 4:
        assert reply.answer(4)["result"] == "REJECTED"
    if reply.code == 0:
        answer = reply.answer()
        proof = certificate_from_bytes(data, "-")
        measured = json.loads(race.read_bytes())
        assert answer["result"] == "VERIFIED"
        assert [answer["a"], answer["b"]] == measured["query"]
        assert answer["verdict"] == proof.verdict.value
        assert confirmed(measured, proof)
        assert_evidence(race_from_file(measured), proof, simple=False)
    return reply


@pytest.mark.parametrize(
    ("target", "seed", "exits"),
    [
        pytest.param("text", 103, (0, 2, 3), id="M-22"),
        pytest.param("race", 107, (0, 2, 3), id="M-23"),
        pytest.param("certificate", 109, (0, 2, 4), id="M-24"),
    ],
)
def test_fuzz_never_crashes(target: str, seed: int, exits: tuple[int, ...]) -> None:
    rng = Random(seed)
    contradiction = EXAMPLES / "contradiction.json"
    if target == "certificate":
        # Exercise acceptance even if every random edit invalidates its proof. A closed walk can repeat.
        conflict = json.loads(CONFLICT.read_bytes())
        conflict["conflict"] *= 2
        assert check_certificate(contradiction, encoded(conflict)).code == 0
        proof = json.loads(PROOF.read_bytes())
        proof["scenarios"]["lower"] = {
            "corrections": {"left": 1, "right": -1}, "times": {"A": 10002, "B": 10003},
        }
        assert check_certificate(CALIBRATED, encoded(proof)).code == 0
    for index in range(240):
        if target == "certificate":
            race, path = rng.choice([(CALIBRATED, PROOF), (contradiction, CONFLICT)])
            data = damaged(json.loads(path.read_bytes()), rng, index)
            reply = check_certificate(race, data)
        else:
            if target == "text":
                data = random_text(rng)
            else:
                data = damaged(draw_race(rng.randint, with_sync=True), rng, index)
            if index % 3 == 0:
                reply = command("threshold", "-", "--sync", "s0", data=data)
            else:
                reply = command("audit", "-", data=data)
        assert reply.code in exits, index
        if reply.code == 2:
            reply.error()
        else:
            assert isinstance(json.loads(reply.out), dict), index
