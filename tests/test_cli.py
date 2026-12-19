"""The public commands from a different working directory, with the examples of sections 6 and 7."""

from __future__ import annotations

import errno
import io
import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from hypothesis import example as explicit_case
from hypothesis import given, settings
from hypothesis import strategies as st

from finishproof.adapters.race_json import read_race
from finishproof.cli import main
from finishproof.domain.model import Scenario
from finishproof.domain.verifier import verify, verify_scenario

from .adapters.test_certificate_json import PHOTO_FINISH_K2
from .domain.races import photo_finish
from .evidence import assert_reaches
from .hostile.support import PROOF, captured_command

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
PHOTO = EXAMPLES / "photo_finish.json"
CALIBRATED = EXAMPLES / "calibrated.json"
TAMPERED = EXAMPLES / "tampered_proof.json"
COMMAND = [sys.executable, "-m", "finishproof"]
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONIOENCODING": "ascii"}
K = 2_000_000_000_000
Document = dict[str, Any]

AUDIT_FIELDS = ["verdict", "a", "b", "gap", "possible", "recorded_lead", "assume", "certificate"]
VERIFY_FIELDS = ["result", "verdict", "a", "b", "reason", "detail", "assume"]
THRESHOLD_FIELDS = [
    "sync", "result", "winner", "k", "smallest_consistent_k", "certificate_k",
    "certificate", "counterexample", "smallest_consistent_scenario", "conflict_below",
]


def run(
    cwd: Path, *args: str | Path, code: int = 0, data: bytes = b"", command: list[str] = COMMAND
) -> str:
    completed = subprocess.run(
        [*command, *args], cwd=cwd, env=ENV, input=data, capture_output=True, timeout=15
    )
    out, err = completed.stdout.decode("ascii"), completed.stderr.decode("ascii")
    assert "Traceback" not in out + err
    assert completed.returncode == code, (out, err)
    if code in (1, 2):
        assert out == ""
        assert err.strip()
        return err
    assert err == ""
    assert out.strip()
    if "--json" not in args:
        assert all(len(line) <= 80 for line in out.splitlines())
    return out


def document(cwd: Path, *args: str | Path, code: int = 0, data: bytes = b"") -> Document:
    def unique(pairs: list[tuple[str, Any]]) -> Document:
        assert len(dict(pairs)) == len(pairs)
        return dict(pairs)

    text = run(cwd, *args, "--json", code=code, data=data)
    answer = json.loads(text, object_pairs_hook=unique)
    fields = {"audit": AUDIT_FIELDS, "verify": VERIFY_FIELDS, "threshold": THRESHOLD_FIELDS}
    assert list(answer) == fields[args[0]]
    return answer


def example(path: Path) -> Document:
    return json.loads(path.read_bytes())


def encoded(value: Document) -> bytes:
    return json.dumps(value).encode("ascii")


def test_version_is_available_without_a_race(tmp_path: Path) -> None:
    assert re.search(r"\b\d+\.\d+\.\d+\b", run(tmp_path, "--version"))


@pytest.mark.parametrize(
    ("command", "options"),
    [
        ("", ("audit", "verify", "threshold", "--version")),
        ("audit", ("RACE", "--assume", "--proof", "--json")),
        ("verify", ("RACE", "CERTIFICATE", "--assume", "--json")),
        ("threshold", ("RACE", "--sync", "--json")),
    ],
)
def test_help_fits_one_screen_and_its_examples_run_from_a_fresh_copy(
    tmp_path: Path, command: str, options: tuple[str, ...]
) -> None:
    help_text = run(tmp_path, *command.split(), "--help")
    assert len(help_text.splitlines()) <= 24
    assert all(option in help_text for option in (*options, "--help"))
    examples = help_text.split("Examples", 1)[1]
    commands = re.findall(r"^  finishproof (.+)$", examples, re.M)
    assert sum(line.startswith(command) for line in commands) == 2
    shutil.copytree(EXAMPLES, tmp_path / "examples")
    for line in commands:
        run(tmp_path, *line.split())


def test_missing_command_sends_the_same_help_to_standard_error(tmp_path: Path) -> None:
    assert run(tmp_path, code=2) == run(tmp_path, "--help")


def test_unknown_command_lists_commands_and_points_to_help(tmp_path: Path) -> None:
    error = run(tmp_path, "inspect", code=2)
    assert all(word in error for word in ("audit", "verify", "threshold", "--help"))


@pytest.mark.parametrize(
    ("name", "verdict", "gap", "possible", "lead"),
    [
        ("photo_finish", "UNDECIDED", [-1, 11], ["A", "TIE", "B"], 5),
        ("calibrated", "A_PROVEN", [1, 9], ["A"], 5),
        ("one_clock", "A_PROVEN", [3, 7], ["A"], 5),
        ("exact_tie", "TIE_PROVEN", [0, 0], ["TIE"], 0),
        ("shared_flash", "A_PROVEN", [1, 5], ["A"], 5),
        ("contradiction", "INCONSISTENT", None, [], 5),
    ],
)
def test_audit_reports_the_worked_gap_and_writes_a_verifiable_certificate(
    tmp_path: Path, name: str, verdict: str, gap: list[int] | None, possible: list[str], lead: int
) -> None:
    race = EXAMPLES / f"{name}.json"
    proof = tmp_path / "answer.json"
    proof.write_bytes(b"old contents")
    code = 3 if verdict == "INCONSISTENT" else 0
    answer = document(tmp_path, "audit", race, "--proof", proof.name, code=code)
    assert (answer["a"], answer["b"], answer["verdict"]) == ("A", "B", verdict)
    assert (answer["gap"], answer["possible"], answer["recorded_lead"]) == (gap, possible, lead)
    assert answer["assume"] is None
    certificate = example(proof)
    assert answer["certificate"] == certificate
    assert certificate["verdict"] == verdict
    assert certificate.get("gap") == gap
    assert document(tmp_path, "verify", race, proof) == {
        "result": "VERIFIED", "verdict": verdict, "a": "A", "b": "B",
        "reason": None, "detail": None, "assume": None,
    }
    text = run(tmp_path, "verify", race, proof)
    assert "VERIFIED" in text and verdict in text
    first, _ = opening(text.splitlines(), "VERIFIED")
    if len(first) <= 80:
        assert first == text.splitlines()[0]
    claim = {
        "UNDECIDED": "A or B may have won", "A_PROVEN": "A won", "TIE_PROVEN": "A and B tied",
        "INCONSISTENT": "The measurements contradict each other",
    }[verdict]
    assert first.startswith(f"VERIFIED  {claim},")
    assert first.endswith(f"and the certificate proves it ({verdict}).")
    assert ("conflict" if gap is None else "chain") in text.lower()


def test_only_the_lower_bound_of_the_tampered_proof_was_changed(tmp_path: Path) -> None:
    answer = document(tmp_path, "verify", CALIBRATED, TAMPERED, code=4)
    assert answer["result"] == "REJECTED" and answer["verdict"] == "A_PROVEN"
    assert answer["reason"] == "R_CHAIN_WEIGHT" and answer["assume"] is None
    text = run(tmp_path, "verify", CALIBRATED, TAMPERED, code=4)
    assert "REJECTED" in text and "R_CHAIN_WEIGHT" in text
    first = text.splitlines()[0]
    assert first.startswith("REJECTED  ") and "R_CHAIN_WEIGHT" in first and first.endswith(".")
    assert "does not prove that A won" in first
    for detail in (text, answer["detail"]):
        assert "-1" in detail and "-2" in detail
    restored = example(TAMPERED)
    assert restored["gap"] == [2, 9]
    restored["gap"][0] = 1
    assert document(tmp_path, "verify", CALIBRATED, "-", data=encoded(restored))["result"] == "VERIFIED"


@pytest.mark.parametrize(
    ("k", "verdict", "gap", "possible"),
    [
        (4, "UNDECIDED", [-1, 11], ["A", "TIE", "B"]),
        (3, "A_OR_TIE", [0, 10], ["A", "TIE"]),
        (2, "A_PROVEN", [1, 9], ["A"]),
        (1, "A_PROVEN", [2, 8], ["A"]),
        (0, "A_PROVEN", [3, 7], ["A"]),
        (K, "UNDECIDED", [-1, 11], ["A", "TIE", "B"]),
    ],
)
def test_audit_and_verify_use_the_stated_assumption(
    tmp_path: Path, k: int, verdict: str, gap: list[int], possible: list[str]
) -> None:
    option = ("--assume", f"s1={k}")
    answer = document(tmp_path, "audit", "-", *option, data=PHOTO.read_bytes())
    assert (answer["verdict"], answer["gap"], answer["possible"]) == (verdict, gap, possible)
    assert answer["recorded_lead"] == 5
    assert answer["assume"] == {"sync": "s1", "k": k}
    assert list(answer["assume"]) == ["sync", "k"]
    checked = document(tmp_path, "verify", PHOTO, "-", *option, data=encoded(answer["certificate"]))
    assert checked["assume"] == answer["assume"] and checked["result"] == "VERIFIED"


@pytest.mark.parametrize(
    ("k", "verdict", "gap", "possible"),
    [(3, "B_OR_TIE", [-10, 0], ["TIE", "B"]), (2, "B_PROVEN", [-9, -1], ["B"])],
)
def test_reversing_the_query_reverses_the_gap_and_recorded_lead(
    tmp_path: Path, k: int, verdict: str, gap: list[int], possible: list[str]
) -> None:
    race = example(PHOTO)
    race["query"] = ["B", "A"]
    answer = document(tmp_path, "audit", "-", "--assume", f"s1={k}", data=encoded(race))
    assert (answer["a"], answer["b"], answer["recorded_lead"]) == ("B", "A", -5)
    assert (answer["verdict"], answer["gap"], answer["possible"]) == (verdict, gap, possible)


@pytest.mark.parametrize(
    ("winner", "loser", "reverse", "k", "verdict", "claim"),
    [
        ("A", "B", True, 2, "B_PROVEN", "won"),
        ("X" * 64, "A", False, 2, "A_PROVEN", "won"),
        ("Red", "Blue", False, 3, "A_OR_TIE", "won or tied"),
        ("Red", "Blue", True, 3, "B_OR_TIE", "won or tied"),
    ],
)
def test_verify_names_the_winner_of_the_audited_query(
    tmp_path: Path, winner: str, loser: str, reverse: bool, k: int, verdict: str, claim: str
) -> None:
    race = example(PHOTO)
    race["query"] = [loser, winner] if reverse else [winner, loser]
    race["observations"][0]["event"], race["observations"][1]["event"] = winner, loser
    race["sync"][0]["range"] = [-k, k]
    data = encoded(race)
    audit = run(tmp_path, "audit", "-", "--proof", "proof", data=data)
    assert audit.startswith(verdict + "  ") and winner in audit.splitlines()[0]
    checked = run(tmp_path, "verify", "-", "proof", data=data)
    if claim == "won":
        assert audit.splitlines()[0].startswith(f"{verdict}  {winner} won")
        assert checked.splitlines()[0].startswith(f"VERIFIED  {winner} won,")
    headline = " ".join(line.strip() for line in checked.splitlines()[:-1])
    assert headline.startswith("VERIFIED  ") and headline.endswith(f"({verdict}).")
    assert f"{winner} {claim}, and the certificate proves it" in headline
    answer = document(tmp_path, "verify", "-", "proof", data=data)
    assert [answer["a"], answer["b"]] == race["query"]
    assert (answer["result"], answer["verdict"]) == ("VERIFIED", verdict)


def test_rejection_names_the_query_in_the_certificate_even_when_the_race_disagrees(tmp_path: Path) -> None:
    proof = example(TAMPERED)
    proof["query"] = ["Red", "Blue"]
    data = encoded(proof)
    text = run(tmp_path, "verify", CALIBRATED, "-", code=4, data=data)
    assert "does not prove that Red won (R_QUERY)" in text
    answer = document(tmp_path, "verify", CALIBRATED, "-", code=4, data=data)
    assert (answer["a"], answer["b"], answer["reason"]) == ("Red", "Blue", "R_QUERY")


def test_multiple_observations_leave_the_recorded_lead_out_of_the_text(tmp_path: Path) -> None:
    race = example(EXAMPLES / "one_clock.json")
    race["clocks"][0]["correction"] = [-3, 3]
    race["observations"][1]["reading"] = 10003
    race["observations"].append({**race["observations"][0], "id": "extra", "reading": 10001})
    answer = document(tmp_path, "audit", "-", data=encoded(race))
    assert answer["gap"] == [1, 4] and answer["recorded_lead"] is None
    assert "recorded" not in run(tmp_path, "audit", "-", data=encoded(race)).lower()


def test_sync_examples_replace_only_the_range_from_section_three() -> None:
    race = example(PHOTO)
    assert race["clocks"] == [{"id": name, "correction": [-2, 2]} for name in ("left", "right")]
    assert race["observations"] == [
        {"id": "o1", "event": "A", "clock": "left", "reading": 10000, "error": 1},
        {"id": "o2", "event": "B", "clock": "right", "reading": 10005, "error": 1},
    ]
    assert race["sync"] == [{"id": "s1", "from": "left", "to": "right", "range": [-4, 4]}]
    race["sync"][0]["range"] = [-2, 2]
    assert example(CALIBRATED) == race
    race["sync"][0]["range"] = [10, 12]
    assert example(EXAMPLES / "contradiction.json") == race


def check_threshold_certificates(cwd: Path, race: Path, answer: Document) -> None:
    def check(certificate: Document, k: int) -> None:
        assumed = f"{answer['sync']}={k}"
        result = document(cwd, "verify", race, "-", "--assume", assumed, data=encoded(certificate))
        assert result["result"] == "VERIFIED"
        assert result["assume"] == {"sync": answer["sync"], "k": k}

    check(answer["certificate"], answer["certificate_k"])
    measured = read_race(race)
    counter = answer["counterexample"]
    if answer["result"] == "AT_MOST":
        next_k = answer["k"] + 1
        assert counter["k"] == next_k and type(counter["gap"]) is int
        scenario = Scenario(**counter["scenario"])
        assert_reaches(measured.with_sync_limit(answer["sync"], next_k), scenario, counter["gap"])
        first, second = measured.query.first, measured.query.second
        winner = answer["winner"]
        assert winner in (first, second)
        other = second if winner == first else first
        assert scenario.times[winner] >= scenario.times[other]
    else:
        assert counter is None
    minimum = answer["smallest_consistent_k"]
    witness = answer["smallest_consistent_scenario"]
    if minimum is None:
        assert answer["result"] == "INCONSISTENT" and witness is None
    else:
        assert type(minimum) is int and 0 <= minimum <= K
        assert isinstance(witness, dict) and list(witness) == ["corrections", "times"]
        limited = measured.with_sync_limit(answer["sync"], minimum)
        rejection = verify_scenario(limited, Scenario(**witness))
        assert rejection is None, rejection.reason.value
    if minimum:
        assert answer["conflict_below"] is not None
        assert answer["conflict_below"]["verdict"] == "INCONSISTENT"
        check(answer["conflict_below"], minimum - 1)
    else:
        assert answer["conflict_below"] is None


@pytest.mark.parametrize("name", ["photo_finish", "calibrated", "contradiction"])
def test_threshold_replaces_the_file_range_and_a_tie_is_possible_one_ms_later(
    tmp_path: Path, name: str
) -> None:
    race = EXAMPLES / f"{name}.json"
    answer = document(tmp_path, "threshold", "-", "--sync", "s1", data=race.read_bytes())
    assert (answer["sync"], answer["result"], answer["winner"]) == ("s1", "AT_MOST", "A")
    assert (answer["k"], answer["smallest_consistent_k"], answer["certificate_k"]) == (2, 0, 2)
    assert answer["certificate"]["gap"] == [1, 9]
    counter = answer["counterexample"]
    assert list(counter) == ["k", "gap", "scenario"]
    assert (counter["k"], counter["gap"]) == (3, 0)
    assert list(counter["scenario"]) == ["corrections", "times"]
    times = counter["scenario"]["times"]
    assert times["A"] == times["B"]
    check_threshold_certificates(tmp_path, race, answer)
    with pytest.raises(AssertionError):
        check_threshold_certificates(tmp_path, race, {**answer, "smallest_consistent_k": 1})
    counter["scenario"]["corrections"] = {}
    with pytest.raises(AssertionError):
        check_threshold_certificates(tmp_path, race, answer)
    text = run(tmp_path, "threshold", race, "--sync", "s1")
    assert text.splitlines()[0].startswith("AT_MOST  A wins whenever sync s1 holds within 2 ms.")
    assert "At k = 2 ms   A won (A_PROVEN), gap [1, 9] ms" in text
    assert re.search(r"k\s*=\s*3.*tie", text, re.I)


def test_threshold_proves_a_win_only_between_the_consistency_and_winning_limits(tmp_path: Path) -> None:
    race = example(PHOTO)
    race["clocks"][0]["correction"] = [0, 0]
    race["clocks"][1]["correction"] = [-6, -3]
    race["observations"][1]["reading"] = 10007
    path = tmp_path / "offset.json"
    path.write_bytes(encoded(race))
    answer = document(tmp_path, "threshold", path, "--sync", "s1")
    assert (answer["result"], answer["winner"], answer["k"]) == ("AT_MOST", "A", 4)
    assert (answer["smallest_consistent_k"], answer["certificate_k"]) == (3, 4)
    assert (answer["counterexample"]["k"], answer["counterexample"]["gap"]) == (5, 0)
    check_threshold_certificates(tmp_path, path, answer)
    for false_minimum, reason in ((2, "R_SCENARIO_VIOLATION"), (4, "R_CYCLE_WEIGHT")):
        with pytest.raises(AssertionError, match=reason):
            check_threshold_certificates(tmp_path, path, {**answer, "smallest_consistent_k": false_minimum})


def opening(lines: list[str], code: str) -> tuple[str, list[str]]:
    assert lines[0].startswith(code + "  ")
    count = 2 if lines[1].startswith("    ") else 1
    sentence = " ".join(line.strip() for line in lines[:count])
    assert sentence.endswith(".")
    assert "#A" not in sentence and "#B" not in sentence
    assert not lines[count].startswith("    ")
    return sentence, lines[count:]


def test_threshold_names_the_winner_and_explains_the_long_sync_before_evidence(tmp_path: Path) -> None:
    race = example(PHOTO)
    sync, winner = "s" * 64, "X" * 64
    race["sync"][0]["id"] = sync
    race["observations"][0]["event"] = race["query"][0] = winner
    text = run(tmp_path, "threshold", "-", "--sync", sync, data=encoded(race))
    first, rest = opening(text.splitlines(), "AT_MOST")
    assert winner in first and "2 ms" in first and "#S" in first
    assert rest[0].strip() == f"#S = {sync}"
    assert rest[1].startswith("At k = 2 ms")


def test_threshold_distinguishes_the_second_winner_from_an_event_named_b(tmp_path: Path) -> None:
    race = example(PHOTO)
    winner = "Y" * 64
    race["query"] = ["B", winner]
    race["observations"][0]["event"] = winner
    text = run(tmp_path, "threshold", "-", "--sync", "s1", data=encoded(race))
    assert text.splitlines()[0].startswith(f"AT_MOST  {winner} wins")
    first, _ = opening(text.splitlines(), "AT_MOST")
    assert first.startswith(f"AT_MOST  {winner} ") and "2 ms" in first


@pytest.mark.parametrize(("query", "reading", "unbeaten"), [
    (["B", "A"], 10002, "A"),
    (["A", "B"], 9998, "B"),
])
def test_threshold_names_the_unbeaten_event_for_identical_gap_bounds(
    tmp_path: Path, query: list[str], reading: int, unbeaten: str
) -> None:
    race = example(PHOTO)
    race["query"] = query
    race["observations"][1]["reading"] = reading
    text = run(tmp_path, "threshold", "-", "--sync", "s1", data=encoded(race))
    assert text.startswith("NEVER  ")
    assert f"At k = 0 ms   {unbeaten} won or tied (B_OR_TIE), gap [-4, 0] ms" in text


def test_threshold_names_the_winner_with_both_thirteen_digit_limits(tmp_path: Path) -> None:
    race = example(PHOTO)
    race["clocks"][0]["correction"] = [10**12, 10**12]
    race["clocks"][1]["correction"] = [-(10**12), 0]
    first, second = race["observations"]
    first["event"] = race["query"][0] = "X" * 64
    first["reading"], second["reading"] = -(10**12), 5 * 10**11
    first["error"] = second["error"] = 0
    text = run(tmp_path, "threshold", "-", "--sync", "s1", data=encoded(race))
    line, _ = opening(text.splitlines(), "AT_MOST")
    assert "X" * 64 in line
    assert "1000000000000 <= k <= 1499999999999" in line


@pytest.mark.parametrize(
    ("result", "winner", "minimum", "certificate_k", "gap", "code"),
    [
        ("NEVER", None, 0, 0, [-1, 3], 0),
        ("ALWAYS", "A", 0, K, [3, 7], 0),
        ("INCONSISTENT", None, None, K, None, 3),
    ],
)
def test_threshold_without_a_cutoff_explains_the_result_and_supplies_its_evidence(
    tmp_path: Path, result: str, winner: str | None, minimum: int | None,
    certificate_k: int, gap: list[int] | None, code: int
) -> None:
    race = example(PHOTO)
    if result == "NEVER":
        race["observations"][1]["reading"] = 10001
    elif result == "ALWAYS":
        race = example(EXAMPLES / "one_clock.json")
        race["clocks"].append({"id": "unused", "correction": [0, 0]})
        start = race["clocks"][0]["id"]
        race["sync"] = [{"id": "s1", "from": start, "to": "unused", "range": [0, 0]}]
    else:
        race["sync"].append({**race["sync"][0], "id": "other", "range": [10, 12]})
    path = tmp_path / "race.json"
    path.write_bytes(encoded(race))
    answer = document(tmp_path, "threshold", path, "--sync", "s1", code=code)
    assert (answer["result"], answer["winner"], answer["k"]) == (result, winner, None)
    assert (answer["smallest_consistent_k"], answer["certificate_k"]) == (minimum, certificate_k)
    assert answer["certificate"].get("gap") == gap
    assert answer["counterexample"] is None
    check_threshold_certificates(tmp_path, path, answer)
    text = run(tmp_path, "threshold", path, "--sync", "s1", code=code)
    assert result in text and "s1" in text and str(certificate_k) in text


@pytest.mark.parametrize(
    ("reading", "k", "code", "phrases"),
    [
        (10005, 2, "A_PROVEN", ("Red won", "every scenario")),
        (9995, 2, "B_PROVEN", ("Blue won", "every scenario")),
        (10005, 3, "A_OR_TIE", ("Red did not lose", "tie is possible")),
        (9995, 3, "B_OR_TIE", ("Blue did not lose", "tie is possible")),
        (9996, 4, "UNDECIDED", ("Blue ahead by 4 ms", "Red may have won")),
        (10000, 4, "UNDECIDED", ("Red, Blue or a tie", "all three")),
    ],
)
def test_audit_opens_with_the_verdict_in_words_using_the_event_names(
    tmp_path: Path, reading: int, k: int, code: str, phrases: tuple[str, str]
) -> None:
    race = example(PHOTO)
    race["query"] = ["Red", "Blue"]
    for observation, event in zip(race["observations"], race["query"]):
        observation["event"] = event
    race["observations"][1]["reading"] = reading
    race["sync"][0]["range"] = [-k, k]
    lines = run(tmp_path, "audit", "-", data=encoded(race)).splitlines()
    assert lines[0].startswith(code + "  ") and lines[0].endswith(".")
    assert all(phrase in lines[0] for phrase in phrases)
    assert code not in lines[1:]


def test_text_scenarios_satisfy_every_measurement_and_show_opposite_winners(tmp_path: Path) -> None:
    text = run(tmp_path, "audit", PHOTO)
    lines = text.splitlines()
    assert lines[0].startswith("UNDECIDED  ")
    assert "A ahead by 5 ms" in lines[0] and "B may have won" in lines[0]
    assert "recorded" in lines[1].lower() and "A" in lines[1] and "5 ms" in lines[1]
    assert "gap" in lines[2].lower() and "[-1, 11]" in lines[2]
    assert all(outcome in lines[3] for outcome in ("A wins", "B wins", "tie"))
    assert re.search(r"B wins\s*\|\s*A wins", text)
    rows = re.findall(r"^\s*([CT]\([^)]+\))\s+([+-]?\d+)\s*\|\s*([+-]?\d+)$", text, re.M)
    assert len(rows) == 4
    for column, gap in [(1, -1), (2, 11)]:
        scenario = {row[0]: int(row[column]) for row in rows}
        left, right = scenario["C(left)"], scenario["C(right)"]
        a, b = scenario["T(A)"], scenario["T(B)"]
        assert -2 <= left <= 2 and -2 <= right <= 2 and -4 <= right - left <= 4
        assert abs(a - left - 10000) <= 1 and abs(b - right - 10005) <= 1
        assert b - a == gap


def test_reading_errors_add_up_for_each_queried_observation_in_both_columns(tmp_path: Path) -> None:
    race = example(EXAMPLES / "one_clock.json")
    race["clocks"][0]["correction"] = [7, 7]
    first, second = race["observations"]
    second["reading"] = 10001
    race["observations"].extend([
        {**first, "id": "extra", "reading": 10001},
        {**first, "id": "flash", "event": "F"},
    ])
    text = run(tmp_path, "audit", "-", data=encoded(race))
    assert "A, B or a tie" in text.splitlines()[0] and "recorded" not in text.lower()
    assert "Reading errors (ms)" in text and "flash" not in text
    # T(A) - C(track) is in [10000, 10001] and T(B) - C(track) in [10000, 10002].
    expected = {"o1": (10000, 1, 0), "o2": (10001, -1, 1), "extra": (10001, 0, -1)}
    for name, (reading, low, high) in expected.items():
        rows = [line for line in text.splitlines() if name in line]
        assert len(rows) == 1 and str(reading) in rows[0]
        assert re.search(rf"\s{low}\s*\|\s*{high}$", rows[0])
    assert len({line.index("|") for line in text.splitlines() if "|" in line}) == 1


def test_text_proves_the_assumed_lower_bound_with_numbered_steps_and_sum(tmp_path: Path) -> None:
    text = run(tmp_path, "audit", PHOTO, "--assume", "s1=2", "--proof", "proof")
    first = text.splitlines()[0]
    assert "assum" in first.lower() and "s1" in first and "2 ms" in first
    steps = re.findall(r"^\s*(\d+)\.\s+(\w+) (\w+) (lower|upper).*<= (-?\d+)$", text, re.M)
    assert steps == [
        ("1", "observation", "o2", "lower", "-10004"),
        ("2", "sync", "s1", "lower", "2"),
        ("3", "observation", "o1", "upper", "10001"),
    ]
    assert re.search(r"Sum.*<= -1\b", text)
    assert text.splitlines()[1].startswith("A_PROVEN  A won")
    verified = run(tmp_path, "verify", "-", "proof", "--assume", "s1=2", data=PHOTO.read_bytes())
    first = verified.splitlines()[0]
    assert "assum" in first.lower() and "s1" in first and "2 ms" in first
    assert verified.splitlines()[1].startswith("VERIFIED  ")


def test_a_tie_needs_both_chains_and_a_reversed_win_uses_the_upper_chain(tmp_path: Path) -> None:
    tie = run(tmp_path, "audit", EXAMPLES / "exact_tie.json")
    assert len(re.findall(r"Sum.*<= 0\b", tie)) == 2
    assert tie.splitlines()[0].startswith("TIE_PROVEN  A and B tied")
    race = example(CALIBRATED)
    race["query"] = ["B", "A"]
    reverse = run(tmp_path, "audit", "-", data=encoded(race))
    assert re.search(r"Sum.*T\(A\) - T\(B\) <= -1\b", reverse)
    assert reverse.splitlines()[0].startswith("B_PROVEN  A won")


def test_contradiction_names_the_three_measurements_and_the_impossible_sum(tmp_path: Path) -> None:
    text = run(tmp_path, "audit", EXAMPLES / "contradiction.json", code=3)
    for name in ("clock left", "clock right", "sync s1"):
        assert name in text
    assert "at least 10" in text and "0 <= -6" in text
    assert text.splitlines()[0].startswith("INCONSISTENT  No scenario")
    steps = [line for line in text.splitlines() if re.match(r"\s*\d+\.", line)]
    assert len(steps) == 3
    assert len({line.index("C(") for line in steps}) == 1
    assert len({line.index("(weight") for line in steps}) == 1
    total = next(line for line in text.splitlines() if "Sum" in line)
    assert total.index("0 <=") == steps[0].index("C(")


def test_long_conflicting_measurements_keep_their_names_and_aligned_limits(tmp_path: Path) -> None:
    race = example(EXAMPLES / "one_clock.json")
    first = race["observations"][0]
    race["observations"].append({**first, "id": "x" * 64, "reading": -(10**12)})
    first["id"] = "y" * 64
    text = run(tmp_path, "audit", "-", data=encoded(race), code=3)
    assert "x" * 64 in text and "y" * 64 in text
    steps = [line for line in text.splitlines() if re.match(r"\s*\d+\.", line)]
    assert len(steps) == 2 and steps[0].index("T(A)") == steps[1].index("T(A)")
    assert "at most -999999999999" in text and "0 <= -1000000009998" in text
    assert sorted(re.findall(r"\(weight (-?\d+)\)", text)) == ["-9999", "-999999999999"]


@pytest.mark.parametrize("length", [4, 14, 64])
def test_event_names_and_large_numbers_fit_in_eighty_columns(tmp_path: Path, length: int) -> None:
    race = example(PHOTO)
    for index, event in enumerate(["X" * length, "Y" * length]):
        race["query"][index] = race["observations"][index]["event"] = event
        race["observations"][index]["reading"] -= 10**12
        race["observations"][index]["id"] = event
    race["sync"][0]["id"] = "s" * 64
    for k in (2, 3, 4, K):
        option = f"{'s' * 64}={k}"
        text = run(tmp_path, "audit", "-", "--assume", option, data=encoded(race))
        first = text.splitlines()[0]
        assert "assum" in first.lower() and f"{k} ms" in first
        assert race["sync"][0]["id"] in text
        code = {2: "A_PROVEN", 3: "A_OR_TIE", 4: "UNDECIDED", K: "UNDECIDED"}[k]
        headline, rest = opening(text.splitlines()[1:], code)
        assert race["query"][0] in headline
        if k >= 4:
            assert race["query"][1] in headline
        if k == 2:
            assert f"{race['query'][0]} won" in headline
        lead = next(i for i, line in enumerate(rest) if line.startswith("Recorded lead"))
        assert all(line.startswith("  #") for line in rest[:lead])
        assert not any(line.startswith("  #") for line in rest[lead:])
        if k == 2:
            steps = [line for line in text.splitlines() if re.match(r"\s*\d+\.", line)]
            assert len(steps) == 3
            assert all(re.search(r"<= -?\d+$", line) for line in steps)
        for event in race["query"]:
            assert event in text
        if length == 4:
            assert "XXXX wins" in text
            if k == 4:
                assert "YYYY wins" in text
        elif length == 64:
            assert f"#A = {'X' * length}" in text and f"#B = {'Y' * length}" in text
        if k == 3:
            winner = "#A" if length == 64 else race["query"][0]
            assert re.search(rf"tie\s*\|\s*{winner} wins", text)


def test_a_tie_names_both_long_events_in_two_lines_before_the_aliases(tmp_path: Path) -> None:
    race = example(EXAMPLES / "exact_tie.json")
    a, b = "X-" * 32, "Y." * 32
    race["query"] = [a, b]
    for observation, event in zip(race["observations"], race["query"]):
        observation["event"] = event
    lines = run(tmp_path, "audit", "-", data=encoded(race)).splitlines()
    headline, rest = opening(lines, "TIE_PROVEN")
    assert f"{a} and {b} tied" in headline
    assert rest[:2] == [f"  #A = {a}", f"  #B = {b}"]
    assert rest[2].startswith("Recorded lead")


EVENT_NAME = st.sampled_from(["A", "B", "X" * 64, "Y" * 64]) | st.from_regex(
    r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", fullmatch=True
)


def event_labels(text: str, query: list[str]) -> dict[str, str]:
    definitions = re.findall(r"^ *(#\w+) = ([\w.-]+)$", text, re.M)
    aliases = dict(definitions)
    assert len(aliases) == len(definitions)
    assert set(re.findall(r"#\w+", text)) == set(aliases)
    if aliases:
        assert aliases == {"#A": query[0], "#B": query[1]}
    return {name: label for label, name in aliases.items()} or {name: name for name in query}


@settings(derandomize=True, database=None, deadline=None, max_examples=80)
@given(st.lists(EVENT_NAME, min_size=2, max_size=2, unique=True), st.booleans())
@explicit_case(["X" * 64, "A"], False)
@explicit_case(["Y" * 64, "B"], True)
@explicit_case(["B", "A"], True)
def test_event_labels_agree_with_json_in_every_part_of_the_report(names: list[str], reverse: bool) -> None:
    race = example(CALIBRATED)
    for observation, name in zip(race["observations"], names):
        observation["event"] = name
    query = race["query"] = names[::-1] if reverse else names
    for k in (2, 4):
        race["sync"][0]["range"] = [-k, k]
        data = encoded(race)
        answer = captured_command(["audit", "-", "--json"], data).answer()
        reply = captured_command(["audit", "-"], data)
        assert reply.code == 0 and not reply.err
        assert [answer["a"], answer["b"]] == query
        lines = reply.out.splitlines()
        assert all(len(line) <= 80 for line in lines)
        labels = event_labels(reply.out, query)
        a, b = (labels[name] for name in query)
        leader, other = (labels[name] for name in names)
        headline, rest = opening(lines, answer["verdict"])
        if a == "#A":
            assert rest[:2] == [f"  #A = {query[0]}", f"  #B = {query[1]}"]
            rest = rest[2:]
        assert f"{leader} by 5 ms" in rest[0]
        assert f"T({b}) - T({a})" in rest[1]
        times = re.findall(r"T\(([^)]+)\)", reply.out)
        if k == 2:
            assert answer["verdict"] == ("B_PROVEN" if reverse else "A_PROVEN")
            winner = answer["b"] if reverse else answer["a"]
            assert headline.startswith(f"{answer['verdict']}  {winner} won")
            assert f"{leader} wins" in rest[2]
            assert times == [b, a, other, leader, leader, other]
        else:
            assert answer["verdict"] == "UNDECIDED"
            assert all(name in headline for name in names)
            if headline.startswith("UNDECIDED  The readings"):
                assert f"{names[0]} ahead" in headline and f"{names[1]} may have won" in headline
            else:
                assert f"{query[0]} or {query[1]} could win" in headline
            assert f"{a} wins, tie, {b} wins" in rest[2]
            assert re.search(rf"{re.escape(b)} wins\s*\|\s*{re.escape(a)} wins", reply.out)
            assert times[:2] == [b, a] and sorted(times[2:]) == sorted([a, b])
            rows = re.findall(r"^ +T\(([^)]+)\)\s+(-?\d+)\s*\|\s*(-?\d+)$", reply.out, re.M)
            for column, bound in enumerate(("lower", "upper"), 1):
                expected = answer["certificate"]["scenarios"][bound]["times"]
                assert {row[0]: int(row[column]) for row in rows} == {
                    labels[name]: time for name, time in expected.items()
                }


def test_assumed_sync_and_equal_names_in_different_lists_keep_distinct_aliases(tmp_path: Path) -> None:
    race = example(PHOTO)
    name = "L" * 64
    race["query"][0] = race["observations"][0]["event"] = name
    race["sync"][0]["id"] = race["observations"][0]["id"] = name
    race["clocks"][0]["id"] = race["observations"][0]["clock"] = race["sync"][0]["from"] = name
    text = run(tmp_path, "audit", "-", "--assume", f"{name}=2", data=encoded(race))
    assert "sync #S" in text.splitlines()[0] and "sync #S lower" in text
    assert text.count("T(#A)") == 3 and text.count("T(#B)") == 3
    aliases = re.findall(rf"^ *(#\w+) = {name}$", text, re.M)
    assert len(set(aliases)) == len(aliases) == 4
    assert "#S" in aliases and "#A" in aliases
    assert len(set(re.findall(r"C\((#\w+)\)", text))) == 1


@pytest.mark.parametrize(
    "args",
    [
        (), ("inspect", PHOTO), ("audit",), ("audit", PHOTO, "--js"), ("audit", PHOTO, "extra"),
        ("audit", PHOTO, "--proof", "-"), ("audit", PHOTO, "--proof"), ("audit", PHOTO, "--sync", "s1"),
        ("verify", PHOTO), ("verify", "-", "-"), ("verify", PHOTO, TAMPERED, "--proof", "proof"),
        ("audit", PHOTO, "--assume", "s1=2", "--assume", "s1=3"),
        ("audit", PHOTO, "--proof", "first", "--proof", "second"),
        ("threshold", PHOTO), ("threshold", PHOTO, "--sync", "s1", "--assume", "s1=4"),
        ("--version", "extra"), ("audit", PHOTO, "--unknown-\u2603\noption"),
    ],
)
def test_wrong_arguments_are_errors_with_empty_stdout(tmp_path: Path, args: tuple[str | Path, ...]) -> None:
    run(tmp_path, *args, code=2)


def test_missing_arguments_are_identified_by_name(tmp_path: Path) -> None:
    assert "certificate" in run(tmp_path, "verify", PHOTO, code=2).lower()
    assert "--sync" in run(tmp_path, "threshold", PHOTO, code=2)


@pytest.mark.parametrize(
    "value",
    ["", "s1", "=2", "s1=", "s1=-1", "s1=2.0", "s1=1e2", "s1=2=3", "s1=2_0", "s1=\uff12",
     "s1=+1", "s1= 2", "s1=2000000000001", pytest.param("s1=" + "9" * 5000, id="huge")],
)
def test_assumptions_require_an_id_and_an_in_range_unsigned_integer(tmp_path: Path, value: str) -> None:
    assert "--assume" in run(tmp_path, "audit", PHOTO, "--assume", value, "--json", code=2)


@pytest.mark.parametrize("sync", ["_bad", "", "s/1", "s\u2603", "s" * 65])
@pytest.mark.parametrize("command", ["audit", "verify", "threshold"])
def test_invalid_sync_identifiers_precede_file_and_stdin_reads(
    command: str, sync: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    option, value = ("--sync", sync) if command == "threshold" else ("--assume", f"{sync}=2")
    proof = ["missing-proof"] if command == "verify" else []
    with io.TextIOWrapper(io.BytesIO(b"{")) as source:
        monkeypatch.setattr(sys, "stdin", source)
        for race in ("-", "missing-race"):
            assert main([command, race, *proof, option, value]) == 2
            assert source.buffer.tell() == 0
            captured = capsys.readouterr()
            assert not captured.out and option in captured.err and "E_REFERENCE" not in captured.err


@pytest.mark.parametrize(
    "args",
    [("audit", PHOTO, "--assume", "other=2"), ("verify", PHOTO, TAMPERED, "--assume", "other=2"),
     ("threshold", PHOTO, "--sync", "other")],
)
def test_an_unknown_sync_is_a_reference_error_at_the_option(
    tmp_path: Path, args: tuple[str | Path, ...]
) -> None:
    error = run(tmp_path, *args, code=2)
    assert error.startswith(f"error[E_REFERENCE] {args[-2]}:")


@pytest.mark.parametrize(
    ("data", "code"),
    [(b" ", "E_EMPTY"), (b"[]", "E_TYPE"), (b"{", "E_JSON"), (b"x" * 65537, "E_TOO_LARGE"),
     (b'{"version":1,"version":1}', "E_DUPLICATE_KEY")],
)
def test_invalid_race_precedes_even_an_unreadable_certificate(tmp_path: Path, data: bytes, code: str) -> None:
    error = run(tmp_path, "verify", "-", "missing", "--json", code=2, data=data)
    assert error.startswith(f"error[{code}]")


def test_verify_checks_the_query_before_opening_the_certificate(tmp_path: Path) -> None:
    race = example(PHOTO)
    race["query"] = ["A", "A"]
    error = run(tmp_path, "verify", "-", "missing", data=encoded(race), code=2)
    assert error.startswith("error[E_QUERY] $.query[1]:")


def test_verification_checks_the_last_race_rule_before_reading_the_certificate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    race = example(PHOTO)
    race["query"] = ["A", "A"]
    path = tmp_path / "race.json"
    path.write_bytes(encoded(race))
    with io.TextIOWrapper(io.BytesIO(b"bad certificate")) as source:
        monkeypatch.setattr(sys, "stdin", source)
        assert main(["verify", str(path), "-"]) == 2
        assert source.buffer.tell() == 0
    captured = capsys.readouterr()
    assert not captured.out and captured.err.startswith("error[E_QUERY] $.query[1]:")
    error = run(tmp_path, "verify", path, "missing.json", code=2)
    assert error.startswith("error[E_QUERY] $.query[1]:")


def test_verification_reads_both_inputs_when_the_race_is_valid() -> None:
    with patch("finishproof.application.verify.check", wraps=verify) as check:
        reply = captured_command(["verify", "-", str(PROOF), "--json"], CALIBRATED.read_bytes())
    assert reply.answer()["result"] == "VERIFIED"
    check.assert_called_once_with(photo_finish(-2, 2), PHOTO_FINISH_K2)


@pytest.mark.parametrize("value", ["s1=x", "s1=-1", "unknown=2000000000001", "=2"])
def test_verify_rejects_malformed_assumptions_before_reading_the_race(
    tmp_path: Path, value: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = example(PHOTO)
    data["query"] = ["A", "A"]
    args = ("verify", "-", "missing", "--assume", value)
    with io.TextIOWrapper(io.BytesIO(encoded(data))) as source:
        monkeypatch.setattr(sys, "stdin", source)
        assert main(args) == 2
        assert source.buffer.tell() == 0
    captured = capsys.readouterr()
    assert not captured.out and "--assume" in captured.err
    assert "--assume" in run(tmp_path, *args, data=PHOTO.read_bytes(), code=2)


def test_verify_validates_the_race_before_looking_up_the_assumed_sync(tmp_path: Path) -> None:
    data = example(PHOTO)
    data["query"] = ["A", "A"]
    args = ("verify", "-", "missing", "--assume", "unknown=2")
    assert run(tmp_path, *args, data=encoded(data), code=2).startswith("error[E_QUERY] $.query")


def test_verify_leaves_certificate_stdin_unread_for_an_unknown_sync(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with io.TextIOWrapper(io.BytesIO(b"{")) as source:
        monkeypatch.setattr(sys, "stdin", source)
        assert main(["verify", str(PHOTO), "-", "--assume", "other=0"]) == 2
        assert source.buffer.tell() == 0
    captured = capsys.readouterr()
    assert not captured.out and captured.err.startswith("error[E_REFERENCE] --assume:")


def test_invalid_certificate_is_an_input_error_and_filename_errors_are_escaped(tmp_path: Path) -> None:
    assert "E_FIELD" in run(tmp_path, "verify", PHOTO, "-", data=b"{}", code=2)
    error = run(tmp_path, "audit", "x" * 100 + "\u2603\nrace.json", code=2)
    assert "E_IO" in error and "\\u2603\\x0a" in error and "..." in error
    assert "race.json:" in error
    assert len(error.splitlines()) == 1


@pytest.mark.parametrize("args", [("audit", "-"), ("verify", PHOTO, "-")])
def test_a_file_error_identifies_standard_input(tmp_path: Path, args: tuple[str | Path, ...]) -> None:
    error = run(tmp_path, *args, data=b"", code=2)
    assert error.startswith("error[E_EMPTY] standard input:")


def test_the_proof_destination_error_explains_standard_input(tmp_path: Path) -> None:
    error = run(tmp_path, "audit", PHOTO, "--proof", "-", code=2)
    assert "--proof" in error and "standard input" in error


@pytest.mark.parametrize("target", ["missing/proof.json", "directory"])
def test_failed_proof_writes_leave_no_verdict_or_temporary_file(tmp_path: Path, target: str) -> None:
    directory = tmp_path / "directory"
    directory.mkdir()
    error = run(tmp_path, "audit", PHOTO, "--json", "--proof", target, code=2)
    assert "E_IO" in error and target in error
    assert list(tmp_path.iterdir()) == [directory] and not list(directory.iterdir())


@pytest.mark.parametrize("target", ["race", "sub/../race", "hardlink", "symlink"])
def test_a_proof_cannot_replace_the_race_through_another_name(tmp_path: Path, target: str) -> None:
    (tmp_path / "sub").mkdir()
    path = tmp_path / "race"
    path.write_bytes(PHOTO.read_bytes())
    if target == "hardlink":
        (tmp_path / target).hardlink_to(path)
    if target == "symlink":
        try:
            (tmp_path / target).symlink_to(path)
        except OSError:
            if os.name == "nt":
                pytest.skip("creating a symbolic link needs permission on Windows")
            raise
    assert "E_IO" in run(tmp_path, "audit", "race", "--proof", target, code=2)
    assert (tmp_path / target).samefile(path)
    assert path.read_bytes() == PHOTO.read_bytes()


def test_a_proof_cannot_replace_the_file_redirected_to_standard_input(tmp_path: Path) -> None:
    race = tmp_path / "race"
    race.write_bytes(PHOTO.read_bytes())
    with race.open("rb") as source:
        completed = subprocess.run(
            [*COMMAND, "audit", "-", "--proof", race], stdin=source, cwd=tmp_path, env=ENV,
            capture_output=True, timeout=10,
        )
    assert completed.returncode == 2 and not completed.stdout
    assert b"E_IO" in completed.stderr and b"Traceback" not in completed.stderr
    assert race.read_bytes() == PHOTO.read_bytes()


def test_a_failed_atomic_move_leaves_the_previous_certificate_intact(tmp_path: Path) -> None:
    path = tmp_path / "proof"
    path.write_bytes(b"previous")
    script = """
import os, runpy
from pathlib import Path
def fail(source: str, target: str) -> None:
    assert Path(source).parent == Path(target).resolve().parent
    assert Path(source).read_bytes() and Path(target).read_bytes() == b'previous'
    raise OSError
os.replace = fail
runpy.run_module('finishproof', run_name='__main__')
"""
    error = run(tmp_path, "audit", PHOTO, "--proof", path, code=2, command=[sys.executable, "-c", script])
    assert "E_IO" in error
    assert list(tmp_path.iterdir()) == [path] and path.read_bytes() == b"previous"


def test_an_unexpected_failure_reports_one_line_and_no_verdict(tmp_path: Path) -> None:
    script = """
from unittest.mock import patch
from finishproof.cli import main
with patch('finishproof.cli.audit', side_effect=RuntimeError('unexpected\\nsecond line')):
    raise SystemExit(main())
"""
    error = run(tmp_path, "audit", PHOTO, "--json", code=1, command=[sys.executable, "-c", script])
    assert len(error.splitlines()) == 1 and "internal" in error.lower()
    assert "RuntimeError" in error and "unexpected" not in error


def test_a_failed_self_check_reports_its_explanation_without_a_verdict(tmp_path: Path) -> None:
    script = """
from unittest.mock import patch
from finishproof.application.audit import InternalError
from finishproof.cli import main
failure = InternalError("the certificate of the audit was rejected: R_CHAIN_WEIGHT")
with patch("finishproof.cli.audit", side_effect=failure):
    raise SystemExit(main())
"""
    error = run(tmp_path, "audit", PHOTO, code=1, command=[sys.executable, "-c", script])
    assert error.startswith("finishproof: internal error: ") and "R_CHAIN_WEIGHT" in error


@pytest.mark.parametrize("failure", ["write", "flush"])
def test_a_full_output_stream_is_an_io_error(
    failure: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class FullStream(io.StringIO):
        def write(self, text: str) -> int:
            if failure == "write":
                raise OSError(errno.ENOSPC, "disk full")
            return super().write(text)

        def flush(self) -> None:
            raise OSError(errno.ENOSPC, "disk full")

    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", FullStream())
        code = main(["audit", str(PHOTO)])
    assert code == 2
    error = capsys.readouterr().err
    assert error.startswith("error[E_IO] standard output:") and "cannot be written" in error


def test_a_write_failure_leaves_only_the_start_of_the_answer_on_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    prefix = b"A_PROVEN  A won"

    class FullAfterPrefix(io.BytesIO):
        def write(self, data: bytes | memoryview) -> int:
            if self.tell():
                raise OSError(errno.ENOSPC, "disk full")
            return super().write(data[:len(prefix)])

    with io.TextIOWrapper(FullAfterPrefix()) as stream, monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", stream)
        assert main(["audit", str(CALIBRATED)]) == 2
        assert stream.buffer.getvalue() == prefix
    assert capsys.readouterr().err.startswith("error[E_IO] standard output:")


@pytest.mark.skipif(not Path("/dev/full").is_char_device(), reason="requires the full device")
def test_redirecting_to_dev_full_reports_one_error_even_after_shutdown(tmp_path: Path) -> None:
    with open("/dev/full", "wb") as stream:
        completed = subprocess.run(
            [*COMMAND, "audit", PHOTO], cwd=tmp_path, env=ENV, stdout=stream,
            stderr=subprocess.PIPE, timeout=10,
        )
    assert completed.returncode == 2
    assert completed.stderr.startswith(b"error[E_IO] standard output:")
    assert len(completed.stderr.splitlines()) == 1


@pytest.mark.parametrize("option", ["--help", "--version"])
def test_short_writes_are_output_errors_even_without_a_race(
    option: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class ShortStream(io.StringIO):
        def write(self, text: str) -> int:
            return super().write(text[:1])

    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", ShortStream())
        code = main([option])
    assert code == 2 and "error[E_IO] standard output:" in capsys.readouterr().err


def test_a_closed_output_pipe_stops_without_a_traceback(tmp_path: Path) -> None:
    read_end, write_end = os.pipe()
    os.close(read_end)
    with os.fdopen(write_end, "wb") as stream:
        completed = subprocess.run(
            [*COMMAND, "audit", PHOTO, "--json"], cwd=tmp_path, env=ENV, stdout=stream,
            stderr=subprocess.PIPE, timeout=10,
        )
    assert completed.stderr == b""


@pytest.mark.skipif(os.name != "posix", reason="needs a non-blocking POSIX pipe")
def test_output_retries_only_the_unwritten_bytes_after_partial_progress(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class PartialWriter(io.FileIO):
        paused = False

        def write(self, data: bytes | memoryview) -> int:
            written = super().write(data[:37])
            assert written is not None
            if not self.paused:
                self.paused = True
                raise BlockingIOError(errno.EAGAIN, "write would block", written)
            return written

    reader, writer = os.pipe()
    with os.fdopen(reader, "rb") as source:
        os.set_blocking(writer, False)
        with io.TextIOWrapper(PartialWriter(writer, "wb")) as stream, monkeypatch.context() as patch:
            patch.setattr(sys, "stdout", stream)
            assert main(["verify", str(CALIBRATED), str(TAMPERED), "--json"]) == 4
        answer = json.loads(source.read())
    assert (answer["result"], answer["reason"]) == ("REJECTED", "R_CHAIN_WEIGHT")


@pytest.mark.skipif(os.name != "posix", reason="needs a non-blocking POSIX pipe")
def test_a_full_nonblocking_pipe_delivers_the_whole_json_without_changing_mode(tmp_path: Path) -> None:
    race = example(PHOTO)
    for index in range(60):
        race["observations"].append({
            "id": f"extra{index}", "event": f"{index:064}", "clock": "left", "reading": 0, "error": 0,
        })
    path = tmp_path / "large.json"
    path.write_bytes(encoded(race))
    script = """
import os
from finishproof.cli import main
os.set_blocking(1, False)
try:
    while True:
        os.write(1, b' ' * 4096)
except BlockingIOError:
    pass
code = main()
assert not os.get_blocking(1)
raise SystemExit(code)
"""
    with subprocess.Popen(
        [sys.executable, "-c", script, "audit", path, "--json"], cwd=tmp_path, env=ENV,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ) as process:
        # Let the writer reach the full pipe before the first read.
        with suppress(subprocess.TimeoutExpired):
            process.wait(timeout=1)
        out, err = process.communicate(timeout=5)
    assert process.returncode == 0 and not err, err
    answer = json.loads(out)
    assert answer["verdict"] == "UNDECIDED" and answer["gap"] == [-1, 11]
    for scenario in answer["certificate"]["scenarios"].values():
        assert set(scenario["times"]) == {o["event"] for o in race["observations"]}


def test_a_keyboard_interrupt_stops_without_a_traceback(tmp_path: Path) -> None:
    script = """
from unittest.mock import patch
from finishproof.cli import main
with patch('finishproof.cli.audit', side_effect=KeyboardInterrupt):
    raise SystemExit(main())
"""
    completed = subprocess.run(
        [sys.executable, "-c", script, "audit", PHOTO], cwd=tmp_path, env=ENV, capture_output=True, timeout=10
    )
    assert completed.returncode != 0 and not completed.stdout
    assert b"Traceback" not in completed.stderr
