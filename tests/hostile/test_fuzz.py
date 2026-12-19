"""Reproducible CLI fuzzing of text, syntax and individual fields of valid documents."""

import json
from random import Random
from typing import Any

import pytest

from tests.strategies import draw_race

from .support import CALIBRATED, EXAMPLES, PROOF, ROOT, Document, command, encoded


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
    conflict = ROOT / "tests" / "adapters" / "contradiction.certificate.json"
    for index in range(240):
        if target == "certificate":
            race, proof = rng.choice([(CALIBRATED, PROOF), (EXAMPLES / "contradiction.json", conflict)])
            data = damaged(json.loads(proof.read_bytes()), rng, index)
            reply = command("verify", race, "-", data=data)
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
