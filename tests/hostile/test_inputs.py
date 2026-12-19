"""Read failures, validation order, and the boundary between bad input and a rejected proof."""

import json
import os
import subprocess
import sys
from contextlib import suppress
from pathlib import Path

import pytest

from .support import CALIBRATED, CONFLICT, PHOTO, PROOF, ROOT, Reply, changed, command, encoded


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
    ("args", "exits"),
    [
        pytest.param((), (2,), id="E-08"),
        pytest.param(("verify", "-", "-"), (2,), id="M-16"),
        pytest.param(("audit", PHOTO, "--proof", "-"), (2,), id="M-17"),
        pytest.param(("audit", PHOTO, "--assume", "s1=0", "--assume", "s1=3"), (2,), id="M-25"),
    ],
)
def test_usage_error(args: tuple[str | Path, ...], exits: tuple[int, ...]) -> None:
    assert command(*args).code in exits


@pytest.mark.parametrize(("query", "error"), [pytest.param(["A", "A"], "E_QUERY", id="M-18")])
def test_race_precedes_proof(query: list[str], error: str, tmp_path: Path) -> None:
    data = changed(PHOTO, query, "query")
    command("verify", "-", tmp_path / "absent", data=data).error(error)


@pytest.mark.parametrize(("destination", "error"), [pytest.param("race.json", "E_IO", id="M-19")])
def test_proof_preserves_race(destination: str, error: str, tmp_path: Path) -> None:
    race = tmp_path / destination
    race.write_bytes(PHOTO.read_bytes())
    command("audit", race, "--proof", race).error(error)
    assert race.read_bytes() == PHOTO.read_bytes()


@pytest.mark.parametrize(("destination", "error"), [pytest.param("redirected.json", "E_IO", id="M-26")])
def test_redirected_race_is_preserved(destination: str, error: str, tmp_path: Path) -> None:
    race = tmp_path / destination
    data = PHOTO.read_bytes()
    race.write_bytes(data)
    for source in ("-", "/dev/stdin", "/dev/fd/0"):
        if source != "-" and not os.path.lexists(source):
            continue
        with race.open("rb") as stream:
            result = subprocess.run(
                [sys.executable, "-m", "finishproof", "audit", source, "--proof", race],
                env={**os.environ, "PYTHONPATH": str(ROOT / "src")}, stdin=stream,
                capture_output=True, timeout=5,
            )
        assert race.read_bytes() == data, source
        assert result.returncode == 2 and result.stdout == b""
        assert result.stderr.startswith(f"error[{error}]".encode("ascii"))


@pytest.mark.skipif(os.name != "posix", reason="needs a non-blocking POSIX pipe")
@pytest.mark.parametrize(("tail", "error"), [pytest.param(b"{}", "E_JSON", id="M-27")])
def test_verify_waits_for_eof(tail: bytes, error: str) -> None:
    reader, writer = os.pipe()
    with os.fdopen(reader, "rb") as source, os.fdopen(writer, "wb", buffering=0) as sink:
        os.set_blocking(reader, False)
        sink.write(PROOF.read_bytes())
        with subprocess.Popen(
            [sys.executable, "-m", "finishproof", "verify", CALIBRATED, "-"],
            env={**os.environ, "PYTHONPATH": str(ROOT / "src")}, stdin=source,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        ) as process:
            # Keep the pipe open after a complete, valid certificate.
            with suppress(subprocess.TimeoutExpired):
                process.wait(timeout=1)
            sink.write(tail)
            sink.close()
            out, err = process.communicate(timeout=5)
        assert not os.get_blocking(reader)
    assert not out
    Reply(process.returncode, out.decode("ascii"), err.decode("ascii")).error(error)


@pytest.mark.parametrize(("assumption", "error"), [pytest.param("absent=2", "E_REFERENCE", id="M-28")])
def test_assumption_precedes_proof(assumption: str, error: str, tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    command("verify", "-", missing, "--assume", assumption, data=b"{}").error("E_FIELD")
    reply = command("verify", PHOTO, missing, "--assume", assumption)
    reply.error(error)
    assert " --assume:" in reply.err


@pytest.mark.parametrize(("sync", "error"), [pytest.param("left", "E_REFERENCE", id="M-20")])
def test_clock_is_not_a_sync(sync: str, error: str) -> None:
    for args in [("threshold", PHOTO, "--sync", sync), ("audit", PHOTO, "--assume", f"{sync}=0")]:
        reply = command(*args)
        reply.error(error)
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


def missing_tie_at_three() -> bytes:
    # Section 6.1 uses the same steps at k = 3. The lower scenario also witnesses the missing tie.
    proof = json.loads(PROOF.read_bytes())
    proof.update(verdict="A_OR_TIE", gap=[0, 10])
    for bound, correction in (("lower", -1), ("upper", 1)):
        scenario = proof["scenarios"][bound]
        scenario["corrections"]["right"] = correction
        scenario["times"]["B"] += correction
    return encoded(proof)


WRONG_VERDICT = changed(PROOF, "B_PROVEN", "verdict")
VIOLATION = changed(PROOF, 0, "scenarios", "lower", "corrections", "left")


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        pytest.param(changed(PROOF, [], "chains", "lower"), "R_BROKEN_CHAIN", id="E-09"),
        pytest.param(
            encoded({"version": 1, "query": ["A", "B"], "verdict": "INCONSISTENT", "conflict": []}),
            "R_OPEN_CYCLE", id="E-10",
        ),
        pytest.param(changed(PROOF, 0, "scenarios", "lower", "times", "X"), "R_SCENARIO_SHAPE", id="A-03"),
        pytest.param(changed(PROOF, ["B", "A"], "query"), "R_QUERY", id="A-04"),
        pytest.param(changed(PROOF, "s2", "chains", "lower", 1, "id"), "R_UNKNOWN_STEP", id="M-29"),
        pytest.param(changed(PROOF, 2, "gap", 0), "R_CHAIN_WEIGHT", id="M-30"),
        pytest.param(VIOLATION, "R_SCENARIO_VIOLATION", id="M-31"),
        pytest.param(
            changed(PROOF, json.loads(PROOF.read_bytes())["scenarios"]["upper"], "scenarios", "lower"),
            "R_SCENARIO_GAP", id="M-32",
        ),
        pytest.param(missing_tie_at_three(), "R_TIE", id="M-33"),
        pytest.param(WRONG_VERDICT, "R_VERDICT", id="M-34"),
        pytest.param(CONFLICT.read_bytes(), "R_CYCLE_WEIGHT", id="M-35"),
    ],
)
def test_proof_rejected(data: bytes, reason: str) -> None:
    options = ("--assume", "s1=3") if reason == "R_TIE" else ()
    answer = command("verify", CALIBRATED, "-", *options, data=data).answer(4)
    assert (answer["result"], answer["reason"]) == ("REJECTED", reason)
    proof = json.loads(data)
    assert answer["verdict"] == proof["verdict"]
    assert [answer["a"], answer["b"]] == proof["query"]
