"""Certificates as JSON: the shape and field order of SPEC.md section 5, and the refusal of every other shape.

The expected files next to this module were written by hand: the certificate of section 5.2 with the chains
of section 6.1 for k = 2, and the conflict of section 6.5.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings

from finishproof.adapters.certificate_json import (
    certificate_from_bytes,
    certificate_from_document,
    certificate_from_json,
    certificate_to_json,
    read_certificate,
    read_verification_inputs,
)
from finishproof.adapters.input_error import ErrorCode, InputError, JsonPath, Position
from finishproof.application.audit import audit
from finishproof.domain.certificate import Chains, ConflictCertificate, ProvenCertificate, Scenarios
from finishproof.domain.model import Interval, MeasurementKind, Query, Scenario, Side, Step, Verdict

from ..domain.races import photo_finish
from ..evidence import assert_evidence
from ..strategies import RaceFile, race_files, race_from_file
from .test_race_json import section_3

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CLOCK, OBSERVATION, SYNC = MeasurementKind.CLOCK, MeasurementKind.OBSERVATION, MeasurementKind.SYNC
UPPER, LOWER = Side.UPPER, Side.LOWER

REPRODUCIBLE = settings(derandomize=True, database=None, deadline=None, max_examples=300)

# Section 5.2, with the chains of section 6.1 for k = 2.
PHOTO_FINISH_K2 = ProvenCertificate(
    query=Query("A", "B"),
    verdict=Verdict.A_PROVEN,
    gap=Interval(1, 9),
    chains=Chains(
        lower=(Step(OBSERVATION, "o2", LOWER), Step(SYNC, "s1", LOWER), Step(OBSERVATION, "o1", UPPER)),
        upper=(Step(OBSERVATION, "o1", LOWER), Step(SYNC, "s1", UPPER), Step(OBSERVATION, "o2", UPPER)),
    ),
    scenarios=Scenarios(
        lower=Scenario({"left": 2, "right": 0}, {"A": 10003, "B": 10004}),
        upper=Scenario({"left": -2, "right": 0}, {"A": 9997, "B": 10006}),
        tie=None,
    ),
)
# Section 6.5.
CONTRADICTION = ConflictCertificate(
    query=Query("A", "B"),
    conflict=(Step(CLOCK, "right", UPPER), Step(SYNC, "s1", LOWER), Step(CLOCK, "left", LOWER)),
)


def expected_text(name: str) -> str:
    # Text mode reads a checkout with Windows line ends as "\n" too.
    return (HERE / name).read_text(encoding="ascii")


def document_of(name: str) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(expected_text(name))
    return document


# Writing


def test_the_hand_written_certificates_hold_for_their_races() -> None:
    assert_evidence(photo_finish(-2, 2), PHOTO_FINISH_K2)
    assert_evidence(photo_finish(10, 12), CONTRADICTION)


@pytest.mark.parametrize(
    ("certificate", "name"),
    [
        pytest.param(PHOTO_FINISH_K2, "photo_finish_k2.certificate.json", id="5.2"),
        pytest.param(CONTRADICTION, "contradiction.certificate.json", id="6.5"),
    ],
)
def test_a_certificate_is_written_exactly_as_the_hand_written_file(
    certificate: ProvenCertificate | ConflictCertificate, name: str
) -> None:
    assert certificate_to_json(certificate) == expected_text(name)


@pytest.mark.parametrize("certificate", [PHOTO_FINISH_K2, CONTRADICTION], ids=["5.2", "6.5"])
def test_the_json_ends_with_exactly_one_newline(certificate: ProvenCertificate | ConflictCertificate) -> None:
    text = certificate_to_json(certificate)
    assert text.endswith("}\n")
    assert not text.endswith("\n\n")


def test_text_outside_ascii_is_written_as_an_escape() -> None:
    forged = ConflictCertificate(Query("\u00c5", "B"), (Step(CLOCK, "cl\u00f6ck", UPPER),))
    text = certificate_to_json(forged)
    assert text.isascii()
    assert '"\\u00c5"' in text
    assert json.loads(text) == {
        "version": 1,
        "query": ["\u00c5", "B"],
        "verdict": "INCONSISTENT",
        "conflict": [{"kind": "clock", "id": "cl\u00f6ck", "side": "upper"}],
    }
    with pytest.raises(InputError) as caught:
        certificate_from_json(text)
    assert (caught.value.code, caught.value.location) == (ErrorCode.ID, ("query", 0))


def test_a_tie_scenario_is_written_as_an_object_and_a_missing_one_as_null() -> None:
    tie = Scenario({"left": 0, "right": 0}, {"A": 10000, "B": 10000})
    with_tie = ProvenCertificate(
        PHOTO_FINISH_K2.query,
        Verdict.UNDECIDED,
        Interval(-1, 11),
        PHOTO_FINISH_K2.chains,
        Scenarios(PHOTO_FINISH_K2.scenarios.lower, PHOTO_FINISH_K2.scenarios.upper, tie),
    )
    written = json.loads(certificate_to_json(with_tie))
    expected = {"corrections": {"left": 0, "right": 0}, "times": {"A": 10000, "B": 10000}}
    assert written["scenarios"]["tie"] == expected
    assert json.loads(certificate_to_json(PHOTO_FINISH_K2))["scenarios"]["tie"] is None


# Reading


@pytest.mark.parametrize(
    ("certificate", "name"),
    [
        pytest.param(PHOTO_FINISH_K2, "photo_finish_k2.certificate.json", id="5.2"),
        pytest.param(CONTRADICTION, "contradiction.certificate.json", id="6.5"),
    ],
)
def test_the_hand_written_file_reads_as_the_certificate(
    certificate: ProvenCertificate | ConflictCertificate, name: str
) -> None:
    assert certificate_from_json(expected_text(name)) == certificate


def test_wrong_content_in_the_right_shape_is_read_as_it_is() -> None:
    # Empty chains, an empty conflict and scenarios with unknown names are for the verifier to reject.
    document = document_of("photo_finish_k2.certificate.json")
    document["chains"] = {"lower": [], "upper": []}
    document["gap"] = [9, 1]
    document["scenarios"]["lower"]["times"] = {"Z": 1}
    read = certificate_from_document(document)
    assert isinstance(read, ProvenCertificate)
    assert read.chains == Chains((), ())
    assert read.gap == Interval(9, 1)
    assert read.scenarios.lower.times == {"Z": 1}
    conflict = {**document_of("contradiction.certificate.json"), "conflict": []}
    assert certificate_from_document(conflict) == ConflictCertificate(Query("A", "B"), ())


# Random races


@REPRODUCIBLE
@given(race_files())
def test_every_certificate_reads_back_equal_names_every_clock_and_event_and_is_written_the_same_each_time(
    race_file: RaceFile,
) -> None:
    race_ = race_from_file(race_file)
    certificate = audit(race_).certificate
    text = certificate_to_json(certificate)
    assert certificate_from_json(text) == certificate
    assert certificate_to_json(audit(race_from_file(race_file)).certificate) == text
    written = json.loads(text)
    clocks = sorted(one["id"] for one in race_file["clocks"])
    events = sorted({one["event"] for one in race_file["observations"]})
    scenarios = [] if written["verdict"] == "INCONSISTENT" else written["scenarios"].values()
    for scenario in scenarios:
        if scenario is not None:
            assert sorted(scenario["corrections"]) == clocks
            assert sorted(scenario["times"]) == events


CHILD = """
import json, sys
from strategies import race_from_file
from finishproof.adapters.certificate_json import certificate_to_json
from finishproof.application.audit import audit

for race_file in json.load(sys.stdin):
    sys.stdout.write(certificate_to_json(audit(race_from_file(race_file)).certificate))
"""


def certificates_in_process(race_files_: list[RaceFile], hash_seed: str) -> str:
    environment = {
        **os.environ,
        "PYTHONHASHSEED": hash_seed,
        "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT / "tests")]),
    }
    completed = subprocess.run(
        [sys.executable, "-c", CHILD],
        cwd=ROOT,
        env=environment,
        input=json.dumps(race_files_),
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout


def test_processes_with_different_hash_seeds_write_the_same_certificates() -> None:
    drawn: list[RaceFile] = []

    @settings(REPRODUCIBLE, max_examples=200)
    @given(race_files())
    def collect(race_file: RaceFile) -> None:
        drawn.append(race_file)

    collect()
    here = "".join(certificate_to_json(audit(race_from_file(one)).certificate) for one in drawn)
    assert len(drawn) == 200
    assert certificates_in_process(drawn, "1") == certificates_in_process(drawn, "2") == here


# Wrong shapes

Change = Callable[[dict[str, Any]], object]


def without(*path: str | int) -> Change:
    def change(document: dict[str, Any]) -> object:
        *outer, last = path
        del inner(document, outer)[last]
        return document

    return change


def setting(value: object, *path: str | int) -> Change:
    def change(document: dict[str, Any]) -> object:
        *outer, last = path
        inner(document, outer)[last] = value
        return document

    return change


def inner(document: Any, path: list[str | int]) -> Any:
    for part in path:
        document = document[part]
    return document


PROVEN = "photo_finish_k2.certificate.json"
CONFLICT = "contradiction.certificate.json"
STEP = {"kind": "sync", "id": "s1", "side": "upper"}
LARGEST = 10_000_000_000_000


def refusal(text: str) -> tuple[str, object]:
    with pytest.raises(InputError) as caught:
        certificate_from_json(text)
    assert all(" " <= char <= "~" for char in str(caught.value))
    return caught.value.code.value, caught.value.location


def test_a_second_verdict_before_the_real_one_is_a_duplicate_key() -> None:
    text = expected_text(PROVEN).replace('"verdict":', '"verdict": "B_PROVEN", "verdict":')
    assert refusal(text) == ("E_DUPLICATE_KEY", ("verdict",))


def test_a_certificate_of_262144_bytes_is_read_and_one_of_262145_is_too_large() -> None:
    text = expected_text(PROVEN).ljust(262_144)
    assert certificate_from_json(text) == PHOTO_FINISH_K2
    assert refusal(text + " ")[0] == "E_TOO_LARGE"


def test_certificate_files_and_standard_input_obey_the_byte_limit(tmp_path: Path) -> None:
    path = tmp_path / PROVEN
    data = (HERE / PROVEN).read_bytes().ljust(262_144)
    path.write_bytes(data)
    assert read_certificate(str(path)) == PHOTO_FINISH_K2
    assert read_certificate("-", stdin=io.BytesIO(data)) == PHOTO_FINISH_K2
    path.write_bytes(data + b" ")
    with pytest.raises(InputError) as caught:
        read_certificate(path)
    assert (caught.value.code, caught.value.location) == (ErrorCode.TOO_LARGE, str(path))
    stream = io.BytesIO(data + b" " * 1000)
    with pytest.raises(InputError) as caught:
        read_certificate("-", stdin=stream)
    assert (caught.value.code, caught.value.location) == (ErrorCode.TOO_LARGE, "-")
    assert stream.tell() == 262_145


@pytest.mark.parametrize("prefix", [b"\xef\xbb\xbf", b"\xed\xa0\x80", b"\xff"])
def test_bad_certificate_encoding_is_refused_at_the_file_name(prefix: bytes) -> None:
    with pytest.raises(InputError) as caught:
        certificate_from_bytes(prefix + (HERE / CONFLICT).read_bytes(), CONFLICT)
    assert (caught.value.code, caught.value.location) == (ErrorCode.ENCODING, CONFLICT)


def test_a_raw_surrogate_in_certificate_text_is_an_encoding_error() -> None:
    assert refusal(expected_text(PROVEN).replace("o2", "\ud800"))[0] == "E_ENCODING"


def test_verification_checks_the_last_race_rule_before_reading_the_certificate(tmp_path: Path) -> None:
    document = section_3()
    document["query"] = ["A", "A"]
    path = tmp_path / "race.json"
    path.write_text(json.dumps(document), encoding="ascii")
    stream = io.BytesIO(b"bad certificate")
    with pytest.raises(InputError) as caught:
        read_verification_inputs(path, "-", stdin=stream)
    assert (caught.value.code, caught.value.location) == (ErrorCode.QUERY, ("query", 1))
    assert stream.tell() == 0
    with pytest.raises(InputError) as caught:
        read_verification_inputs(path, tmp_path / "missing.json")
    assert (caught.value.code, caught.value.location) == (ErrorCode.QUERY, ("query", 1))


def test_verification_reads_both_inputs_when_the_race_is_valid() -> None:
    document = section_3()
    document["sync"][0]["range"] = [-2, 2]
    stream = io.BytesIO(json.dumps(document).encode("ascii"))
    inputs = read_verification_inputs("-", HERE / PROVEN, stdin=stream)
    assert inputs == (photo_finish(-2, 2), PHOTO_FINISH_K2)


def test_a_time_of_10000000000001_is_out_of_range_at_the_event() -> None:
    text = expected_text(PROVEN).replace("10003", "10000000000001")
    assert refusal(text) == ("E_RANGE", ("scenarios", "lower", "times", "A"))


def test_an_exclamation_mark_is_a_malformed_step_identifier() -> None:
    text = expected_text(PROVEN).replace('"o2"', '"!"', 1)
    assert refusal(text) == ("E_ID", ("chains", "lower", 0, "id"))


@pytest.mark.parametrize(
    ("name", "change", "location"),
    [
        (PROVEN, setting("!", "query", 1), ("query", 1)),
        (PROVEN, setting("a" * 65, "chains", "upper", 1, "id"), ("chains", "upper", 1, "id")),
        (CONFLICT, setting("-x", "conflict", 2, "id"), ("conflict", 2, "id")),
        (PROVEN, setting(0, "scenarios", "lower", "times", "!"), ("scenarios", "lower", "times", "!")),
        (
            PROVEN,
            setting(0, "scenarios", "upper", "corrections", "\ud800\x1b"),
            ("scenarios", "upper", "corrections", "\ud800\x1b"),
        ),
    ],
    ids=["event", "chain", "conflict", "scenario event", "scenario clock"],
)
def test_every_certificate_identifier_is_checked_even_in_scenario_keys(
    name: str, change: Change, location: JsonPath
) -> None:
    assert refusal(json.dumps(change(document_of(name)))) == ("E_ID", location)


@pytest.mark.parametrize(
    "path",
    [
        ("gap", 0),
        ("gap", 1),
        ("scenarios", "upper", "times", "B"),
        ("scenarios", "lower", "corrections", "left"),
    ],
    ids=["lower gap", "upper gap", "time", "correction"],
)
@pytest.mark.parametrize("sign", [1, -1], ids=["positive", "negative"])
def test_the_largest_certificate_number_passes_and_one_more_is_out_of_range(
    path: JsonPath, sign: int
) -> None:
    at_limit = setting(sign * LARGEST, *path)(document_of(PROVEN))
    read = certificate_from_json(json.dumps(at_limit))
    assert json.loads(certificate_to_json(read)) == at_limit
    over = setting(sign * (LARGEST + 1), *path)(document_of(PROVEN))
    assert refusal(json.dumps(over)) == ("E_RANGE", path)


@pytest.mark.parametrize(
    ("written", "code"),
    [
        ("1.0", "E_NUMBER"),
        ("1e3", "E_NUMBER"),
        ("-1E400", "E_NUMBER"),
        ("true", "E_TYPE"),
        ('"1"', "E_TYPE"),
        ("null", "E_TYPE"),
        pytest.param("9" * 250_000, "E_RANGE", id="250000 digits"),
    ],
)
def test_a_bad_time_is_refused_at_the_event(written: str, code: str) -> None:
    text = expected_text(PROVEN).replace("10003", written)
    assert refusal(text) == (code, ("scenarios", "lower", "times", "A"))


def test_a_duplicate_key_in_an_unknown_object_precedes_an_unsupported_version() -> None:
    text = r'{"version":2,"extra":[{"k":true,"\u006b":null}]}'
    assert refusal(text) == ("E_DUPLICATE_KEY", ("extra", 0, "k"))
    assert refusal(text + "\nx") == ("E_JSON", Position(2, 1))


def test_only_the_tie_scenario_can_be_null_and_its_values_are_checked_when_present() -> None:
    document = document_of(PROVEN)
    document["scenarios"]["tie"] = {"corrections": {}, "times": {"A": False}}
    assert refusal(json.dumps(document)) == ("E_TYPE", ("scenarios", "tie", "times", "A"))


@pytest.mark.parametrize(
    ("name", "change", "location"),
    [
        # A missing field
        pytest.param(PROVEN, without("version"), ("version",), id="no version"),
        pytest.param(PROVEN, without("verdict"), ("verdict",), id="no verdict"),
        pytest.param(PROVEN, without("query"), ("query",), id="no query"),
        pytest.param(PROVEN, without("gap"), ("gap",), id="no gap"),
        pytest.param(PROVEN, without("chains"), ("chains",), id="no chains"),
        pytest.param(PROVEN, without("chains", "upper"), ("chains", "upper"), id="no upper chain"),
        pytest.param(PROVEN, without("scenarios"), ("scenarios",), id="no scenarios"),
        pytest.param(PROVEN, without("scenarios", "tie"), ("scenarios", "tie"), id="no tie"),
        pytest.param(
            PROVEN, without("scenarios", "lower", "times"), ("scenarios", "lower", "times"), id="no times"
        ),
        pytest.param(
            PROVEN, without("chains", "lower", 1, "side"), ("chains", "lower", 1, "side"), id="no side"
        ),
        pytest.param(CONFLICT, without("conflict"), ("conflict",), id="no conflict"),
        pytest.param(CONFLICT, without("conflict", 0, "id"), ("conflict", 0, "id"), id="no step id"),
        # An unknown field
        pytest.param(PROVEN, setting(1, "signature"), ("signature",), id="unknown at the top"),
        pytest.param(PROVEN, setting([], "chains", "middle"), ("chains", "middle"), id="unknown chain"),
        pytest.param(
            PROVEN, setting(None, "scenarios", "both"), ("scenarios", "both"), id="unknown scenario"
        ),
        pytest.param(
            PROVEN,
            setting({}, "scenarios", "upper", "errors"),
            ("scenarios", "upper", "errors"),
            id="unknown field of a scenario",
        ),
        pytest.param(
            PROVEN, setting(2, "chains", "upper", 0, "weight"), ("chains", "upper", 0, "weight"), id="weight"
        ),
        pytest.param(PROVEN, setting([], "conflict"), ("conflict",), id="proven certificate with a conflict"),
        # The verdict decides the variant.
        pytest.param(
            CONFLICT, setting({"lower": [], "upper": []}, "chains"), ("chains",), id="conflict with chains"
        ),
        pytest.param(CONFLICT, setting([0, 0], "gap"), ("gap",), id="conflict with a gap"),
        pytest.param(PROVEN, setting("INCONSISTENT", "verdict"), ("conflict",), id="bounds and INCONSISTENT"),
        pytest.param(CONFLICT, setting("A_PROVEN", "verdict"), ("gap",), id="conflict and A_PROVEN"),
        # A word outside its set
        pytest.param(PROVEN, setting("A_WON", "verdict"), ("verdict",), id="unknown verdict"),
        pytest.param(PROVEN, setting("a_proven", "verdict"), ("verdict",), id="verdict in lower case"),
        pytest.param(PROVEN, setting(1, "verdict"), ("verdict",), id="verdict not a string"),
        pytest.param(
            PROVEN, setting("event", "chains", "lower", 0, "kind"), ("chains", "lower", 0, "kind"), id="kind"
        ),
        pytest.param(
            PROVEN, setting("Clock", "chains", "lower", 0, "kind"), ("chains", "lower", 0, "kind"), id="Clock"
        ),
        pytest.param(CONFLICT, setting("middle", "conflict", 2, "side"), ("conflict", 2, "side"), id="side"),
        pytest.param(
            CONFLICT, setting(None, "conflict", 2, "side"), ("conflict", 2, "side"), id="null side"
        ),
        # Wrong types and lengths
        pytest.param(PROVEN, setting(2, "version"), ("version",), id="version 2"),
        pytest.param(PROVEN, setting("1", "version"), ("version",), id="version in a string"),
        pytest.param(PROVEN, setting(True, "version"), ("version",), id="version true"),
        pytest.param(PROVEN, setting(["A"], "query"), ("query",), id="query of one event"),
        pytest.param(PROVEN, setting(["A", 2], "query"), ("query", 1), id="query with a number"),
        pytest.param(PROVEN, setting("A,B", "query"), ("query",), id="query in a string"),
        pytest.param(PROVEN, setting([1, 9, 10], "gap"), ("gap",), id="gap of three"),
        pytest.param(PROVEN, setting({"lo": 1, "hi": 9}, "gap"), ("gap",), id="gap as an object"),
        pytest.param(PROVEN, setting([1.0, 9], "gap"), ("gap", 0), id="fraction"),
        pytest.param(PROVEN, setting([1, True], "gap"), ("gap", 1), id="true as a number"),
        pytest.param(PROVEN, setting([1, None], "gap"), ("gap", 1), id="null as a number"),
        pytest.param(PROVEN, setting([1, "9"], "gap"), ("gap", 1), id="number in a string"),
        pytest.param(PROVEN, setting(STEP, "chains", "lower"), ("chains", "lower"), id="chain not a list"),
        pytest.param(
            PROVEN, setting(["sync"], "chains", "upper"), ("chains", "upper", 0), id="step a string"
        ),
        pytest.param(
            PROVEN, setting(1, "chains", "upper", 2, "id"), ("chains", "upper", 2, "id"), id="id a number"
        ),
        pytest.param(PROVEN, setting([], "scenarios", "tie"), ("scenarios", "tie"), id="tie as a list"),
        pytest.param(PROVEN, setting(None, "scenarios", "lower"), ("scenarios", "lower"), id="null lower"),
        pytest.param(
            PROVEN,
            setting([["left", 2]], "scenarios", "lower", "corrections"),
            ("scenarios", "lower", "corrections"),
            id="corrections as a list",
        ),
        pytest.param(
            PROVEN,
            setting(False, "scenarios", "upper", "times", "B"),
            ("scenarios", "upper", "times", "B"),
            id="time false",
        ),
        pytest.param(
            PROVEN,
            setting(0.5, "scenarios", "upper", "corrections", "left"),
            ("scenarios", "upper", "corrections", "left"),
            id="correction a fraction",
        ),
        pytest.param(CONFLICT, setting(STEP, "conflict"), ("conflict",), id="conflict not a list"),
        pytest.param(CONFLICT, lambda document: [document], (), id="certificate in a list"),
    ],
)
def test_a_certificate_of_the_wrong_shape_is_refused_where_it_goes_wrong(
    name: str, change: Change, location: tuple[str | int, ...]
) -> None:
    with pytest.raises(InputError) as caught:
        certificate_from_document(change(document_of(name)))
    assert caught.value.location == location
    assert isinstance(caught.value, ValueError)


def test_a_missing_field_is_reported_before_an_unknown_one_and_in_the_order_of_section_5() -> None:
    document = document_of(PROVEN)
    del document["scenarios"], document["gap"]
    document["extra"] = 1
    with pytest.raises(InputError) as caught:
        certificate_from_document(document)
    assert (caught.value.code, caught.value.location) == (ErrorCode.FIELD, ("gap",))


def test_the_version_is_looked_at_before_anything_else() -> None:
    document = {"version": 2, "verdict": "A_WON", "extra": 1}
    with pytest.raises(InputError) as caught:
        certificate_from_document(document)
    assert (caught.value.code, caught.value.location) == (ErrorCode.VERSION, ("version",))
    assert refusal(json.dumps(document)) == ("E_VERSION", ("version",))


@pytest.mark.parametrize("text", ["", "{", "[1, 2", '{"version": 1} x', "nothing"])
def test_text_that_is_not_json_is_refused_with_a_value_error(text: str) -> None:
    with pytest.raises(InputError) as caught:
        certificate_from_json(text)
    assert isinstance(caught.value, ValueError)
    assert caught.value.code is (ErrorCode.JSON if text else ErrorCode.EMPTY)


@pytest.mark.parametrize("opening", ["[", '{"a": '], ids=["lists", "objects"])
def test_json_nested_deeper_than_the_decoder_can_follow_is_refused_with_a_value_error(opening: str) -> None:
    with pytest.raises(InputError) as caught:
        certificate_from_json(opening * 100_000)
    assert isinstance(caught.value, ValueError)
    assert caught.value.code is (ErrorCode.DEPTH if opening == "[" else ErrorCode.TOO_LARGE)


def test_reading_the_json_goes_through_the_same_checks_of_the_shape() -> None:
    text = expected_text(CONFLICT).replace('"conflict"', '"chains"')
    with pytest.raises(InputError) as caught:
        certificate_from_json(text)
    assert (caught.value.code, caught.value.location) == (ErrorCode.FIELD, ("conflict",))
