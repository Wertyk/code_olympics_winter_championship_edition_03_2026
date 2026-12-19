"""Read failures, validation order, and the boundary between bad input and a rejected proof."""

import json
from pathlib import Path

import pytest

from .support import CALIBRATED, PHOTO, PROOF, changed, command, encoded


def reading(token: bytes) -> bytes:
    race = encoded(json.loads(PHOTO.read_bytes()))
    assert race.count(b"10000") == 1
    return race.replace(b"10000", token)


@pytest.mark.parametrize(
    ("data", "error"),
    [
        pytest.param(b"", "E_EMPTY", id="E-01"),
        pytest.param(b" \t\r\n ", "E_EMPTY", id="E-02"),
        pytest.param(b"{}", "E_FIELD", id="E-03"),
        pytest.param(b"[]", "E_TYPE", id="E-04"),
        pytest.param(changed(PHOTO, [], "query"), "E_TYPE", id="E-05"),
        pytest.param(changed(PHOTO, [], "observations"), "E_REFERENCE", id="E-06"),
        pytest.param(b"\xff\xfe{", "E_ENCODING", id="M-01"),
        pytest.param(b"\xef\xbb\xbf" + PHOTO.read_bytes(), "E_ENCODING", id="M-02"),
        pytest.param(b'{"version":1,"version":2,}', "E_JSON", id="M-03"),
        pytest.param(PHOTO.read_bytes() + b"{}", "E_JSON", id="M-04"),
        pytest.param(changed(PHOTO, 1, "clocks", 0, "drift"), "E_FIELD", id="M-08"),
        pytest.param(b'{"future":true,"version":2}', "E_VERSION", id="M-09"),
        pytest.param(changed(PHOTO, "s", "unit"), "E_UNIT", id="M-10"),
        pytest.param(changed(PHOTO, "_bad", "observations", 0, "id"), "E_ID", id="M-11"),
        pytest.param(changed(PHOTO, [1, -1], "clocks", 0, "correction"), "E_INTERVAL", id="M-12"),
        pytest.param(changed(PHOTO, -1, "observations", 0, "error"), "E_INTERVAL", id="M-13"),
        pytest.param(changed(PHOTO, "lost", "observations", 0, "clock"), "E_REFERENCE", id="M-14"),
        pytest.param(changed(PHOTO, "left", "sync", 0, "to"), "E_SYNC", id="M-15"),
        pytest.param(br'{"clocks":[{"id":"c","\u0069d":"d"}],"version":2}', "E_DUPLICATE_KEY", id="A-01"),
        pytest.param(changed(PHOTO, "o1", "observations", 1, "id"), "E_DUPLICATE_ID", id="A-02"),
    ],
)
def test_race_error(data: bytes, error: str) -> None:
    command("audit", "-", data=data).error(error)


@pytest.mark.parametrize(
    ("tokens", "error"),
    [
        pytest.param((b"NaN", b"Infinity", b"-Infinity"), "E_JSON", id="M-05"),
        pytest.param((b"1.0", b"1e3"), "E_NUMBER", id="M-06"),
        pytest.param((b"true", b"false", b'"10000"', b"null"), "E_TYPE", id="M-07"),
        pytest.param((b"-1000000000001", b"1000000000001", b"9" * 60_000), "E_RANGE", id="H-09"),
    ],
)
def test_reading_error(tokens: tuple[bytes, ...], error: str) -> None:
    for token in tokens:
        command("audit", "-", data=reading(token)).error(error)


@pytest.mark.parametrize(
    "args",
    [
        pytest.param((), id="E-08"),
        pytest.param(("verify", "-", "-"), id="M-16"),
        pytest.param(("audit", PHOTO, "--proof", "-"), id="M-17"),
    ],
)
def test_usage_error(args: tuple[str | Path, ...]) -> None:
    assert command(*args).code == 2


@pytest.mark.parametrize("query", [pytest.param(["A", "A"], id="M-18")])
def test_race_precedes_proof(query: list[str], tmp_path: Path) -> None:
    data = changed(PHOTO, query, "query")
    command("verify", "-", tmp_path / "absent", data=data).error("E_QUERY")


@pytest.mark.parametrize("destination", [pytest.param("race.json", id="M-19")])
def test_proof_preserves_race(destination: str, tmp_path: Path) -> None:
    race = tmp_path / destination
    race.write_bytes(PHOTO.read_bytes())
    command("audit", race, "--proof", race).error("E_IO")
    assert race.read_bytes() == PHOTO.read_bytes()


@pytest.mark.parametrize("sync", [pytest.param("left", id="M-20")])
def test_clock_is_not_a_sync(sync: str) -> None:
    for args in [("threshold", PHOTO, "--sync", sync), ("audit", PHOTO, "--assume", f"{sync}=0")]:
        reply = command(*args)
        reply.error("E_REFERENCE")
        assert f" {args[2]}:" in reply.err


@pytest.mark.parametrize(
    ("data", "error"),
    [
        pytest.param(b"", "E_EMPTY", id="E-07"),
        pytest.param(changed(PROOF, None, "scenarios", "lower"), "E_TYPE", id="M-21"),
    ],
)
def test_proof_input_error(data: bytes, error: str) -> None:
    command("verify", CALIBRATED, "-", data=data).error(error)


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        pytest.param(changed(PROOF, [], "chains", "lower"), "R_BROKEN_CHAIN", id="E-09"),
        pytest.param(changed(PROOF, 0, "scenarios", "lower", "times", "X"), "R_SCENARIO_SHAPE", id="A-03"),
        pytest.param(changed(PROOF, ["B", "A"], "query"), "R_QUERY", id="A-04"),
    ],
)
def test_proof_rejected(data: bytes, reason: str) -> None:
    answer = command("verify", CALIBRATED, "-", data=data).answer(4)
    assert (answer["result"], answer["reason"]) == ("REJECTED", reason)
