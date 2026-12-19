"""The race file of SPEC.md section 3: every input error of section 3.3 at its location, the rules of 3.2, the
limits of 3.1 from both sides, the order of the stages, and the boundary between the reader and the model.

Every faulty file below is the race of section 3 with the fault named in its test and nothing else wrong.
"""

from __future__ import annotations

import io
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from finishproof.adapters.input_error import ErrorCode, InputError, Position
from finishproof.adapters.race_json import (
    LARGEST_RACE_NUMBER,
    MOST_CLOCKS_AND_EVENTS,
    MOST_MEASUREMENTS,
    RACE_FILE_LIMIT,
    race_from_bytes,
    read_race,
)
from finishproof.domain.model import Race, RaceRule

from ..domain.races import clock, observation, photo_finish, race, sync
from ..strategies import RaceFile, race_files, race_from_file

REPRODUCIBLE = settings(derandomize=True, database=None, deadline=None, max_examples=200)
NAME = "race.json"
LARGEST = 1_000_000_000_000
IDENTIFIER_FIELDS = (
    ("clocks", 0, "id"),
    ("observations", 0, "id"),
    ("observations", 0, "event"),
    ("observations", 0, "clock"),
    ("sync", 0, "id"),
    ("sync", 0, "from"),
    ("sync", 0, "to"),
    ("query", 0),
)


def section_3() -> dict[str, Any]:
    """The race file of section 3, a new copy each time."""
    return {
        "version": 1,
        "unit": "ms",
        "clocks": [{"id": "left", "correction": [-2, 2]}, {"id": "right", "correction": [-2, 2]}],
        "observations": [
            {"id": "o1", "event": "A", "clock": "left", "reading": 10000, "error": 1},
            {"id": "o2", "event": "B", "clock": "right", "reading": 10005, "error": 1},
        ],
        "sync": [{"id": "s1", "from": "left", "to": "right", "range": [-4, 4]}],
        "query": ["A", "B"],
    }


def encoded(document: Any) -> bytes:
    return json.dumps(document).encode("ascii")


def setting(value: Any, *path: str | int) -> bytes:
    document = section_3()
    *outer, last = path
    inner(document, outer)[last] = value
    return encoded(document)


def without(*path: str | int) -> bytes:
    document = section_3()
    *outer, last = path
    del inner(document, outer)[last]
    return encoded(document)


def inner(document: Any, path: list[str | int]) -> Any:
    for part in path:
        document = document[part]
    return document


def replaced(old: str, new: str) -> bytes:
    """The text of the race of section 3 on one line, with one piece of it replaced."""
    text = encoded(section_3()).decode("ascii")
    assert text.count(old) == 1
    return text.replace(old, new).encode("utf-8")


def column_of(marker: str, text: bytes) -> Position:
    return Position(1, text.decode("utf-8").index(marker) + 1)


def refusal(data: bytes) -> tuple[str, object]:
    with pytest.raises(InputError) as caught:
        race_from_bytes(data, NAME)
    return caught.value.code.value, caught.value.location


def with_clocks(count: int) -> dict[str, Any]:
    """Section 3 with unobserved clocks added until there are `count`."""
    document = section_3()
    document["clocks"] += [{"id": f"c{index}", "correction": [0, 0]} for index in range(count - 2)]
    return document


def one_clock_with_events(count: int) -> dict[str, Any]:
    """One clock that observes `count` events once each; the query names the first two."""
    return {
        "version": 1,
        "unit": "ms",
        "clocks": [{"id": "c", "correction": [0, 0]}],
        "observations": [
            {"id": f"o{index}", "event": f"e{index}", "clock": "c", "reading": index, "error": 0}
            for index in range(count)
        ],
        "sync": [],
        "query": ["e0", "e1"],
    }


def one_clock_with_observations(count: int) -> dict[str, Any]:
    """One clock that observes A once and B `count - 1` times."""
    document = one_clock_with_events(2)
    document["observations"] += [
        {"id": f"b{index}", "event": "e1", "clock": "c", "reading": 1, "error": 0}
        for index in range(count - 2)
    ]
    return document


def with_syncs(count: int) -> dict[str, Any]:
    document = section_3()
    document["sync"] = [
        {"id": f"s{index}", "from": "left", "to": "right", "range": [-4, 4]} for index in range(count)
    ]
    return document


def padded(data: bytes, size: int) -> bytes:
    return data + b" " * (size - len(data))


# The valid race


def test_the_race_of_section_3_reads_as_the_photo_finish() -> None:
    assert race_from_bytes(encoded(section_3()), NAME) == photo_finish()


def test_a_race_is_read_from_a_file_and_from_standard_input(tmp_path: Path) -> None:
    path = tmp_path / NAME
    path.write_bytes(json.dumps(section_3(), indent=2).encode("ascii"))
    assert read_race(str(path)) == photo_finish()
    assert read_race("-", stdin=io.BytesIO(encoded(section_3()))) == photo_finish()


def test_the_order_of_the_fields_in_the_file_does_not_matter() -> None:
    document = section_3()
    reordered = {key: document[key] for key in reversed(document)}
    reordered["observations"] = [dict(reversed(item.items())) for item in document["observations"]]
    assert race_from_bytes(encoded(reordered), NAME) == photo_finish()


def test_the_first_unknown_field_in_sorted_order_is_reported_in_either_key_order() -> None:
    for fields in ({"zone": 1, "drift": 2}, {"drift": 2, "zone": 1}):
        document = section_3()
        document["clocks"][0].update(fields)
        assert refusal(encoded(document)) == ("E_FIELD", ("clocks", 0, "drift"))


def test_a_value_written_with_escapes_is_the_same_value() -> None:
    assert race_from_bytes(replaced('"unit": "ms"', '"unit": "\\u006d\\u0073"'), NAME) == photo_finish()


@REPRODUCIBLE
@given(race_files(), st.booleans(), st.sampled_from([None, 0, 2]))
def test_a_valid_race_reads_as_the_race_of_the_test_helper(
    race_file: RaceFile, sort_keys: bool, indent: int | None
) -> None:
    data = json.dumps(race_file, sort_keys=sort_keys, indent=indent).encode("ascii")
    assert race_from_bytes(data, NAME) == race_from_file(race_file)


# One test for each error code


def written_to(tmp_path: Path, data: bytes) -> Callable[[], Race]:
    path = tmp_path / NAME
    path.write_bytes(data)
    return lambda: read_race(str(path))


ONE_FAULT_EACH = [
    ("E_TOO_LARGE", padded(encoded(section_3()), RACE_FILE_LIMIT + 1), NAME),
    ("E_ENCODING", b"\xef\xbb\xbf" + encoded(section_3()), NAME),
    ("E_EMPTY", b"", NAME),
    ("E_DEPTH", replaced('["A", "B"]', '["A", "B", [[[[[[[]]]]]]]]'), Position(1, 389)),
    ("E_JSON", replaced('"B"]}', '"B"],}'), Position(1, 383)),
    ("E_DUPLICATE_KEY", replaced('"unit": "ms",', '"unit": "ms", "unit": "ms",'), ("unit",)),
    ("E_FIELD", without("sync"), ("sync",)),
    ("E_TYPE", setting({}, "sync"), ("sync",)),
    ("E_NUMBER", replaced("10000,", "10000.0,"), ("observations", 0, "reading")),
    ("E_RANGE", setting(LARGEST + 1, "observations", 0, "reading"), ("observations", 0, "reading")),
    ("E_VERSION", setting(2, "version"), ("version",)),
    ("E_UNIT", setting("s", "unit"), ("unit",)),
    ("E_ID", setting("o 1", "observations", 0, "id"), ("observations", 0, "id")),
    ("E_DUPLICATE_ID", setting("o1", "observations", 1, "id"), ("observations", 1, "id")),
    ("E_LIMIT", encoded(with_clocks(MOST_CLOCKS_AND_EVENTS - 1)), ("observations", 1, "event")),
    ("E_INTERVAL", setting([2, -2], "clocks", 0, "correction"), ("clocks", 0, "correction")),
    ("E_REFERENCE", setting("middle", "observations", 0, "clock"), ("observations", 0, "clock")),
    ("E_SYNC", setting("left", "sync", 0, "to"), ("sync", 0, "to")),
    ("E_QUERY", setting(["A", "A"], "query"), ("query", 1)),
]


def test_the_positions_of_the_faults_in_the_table_are_where_the_fault_is() -> None:
    faults = {code: data for code, data, _ in ONE_FAULT_EACH}
    assert column_of("[[[[[[[", faults["E_DEPTH"]) == Position(1, 383)
    assert column_of(",}", faults["E_JSON"]) == Position(1, 382)


@pytest.mark.parametrize(("code", "data", "location"), ONE_FAULT_EACH, ids=[one[0] for one in ONE_FAULT_EACH])
def test_a_file_with_one_fault_is_refused_with_its_code_at_its_location(
    tmp_path: Path, code: str, data: bytes, location: object
) -> None:
    assert refusal(data) == (code, location)
    with pytest.raises(InputError) as caught:
        written_to(tmp_path, data)()
    file_location = str(tmp_path / NAME) if location == NAME else location
    assert (caught.value.code.value, caught.value.location) == (code, file_location)


def test_a_missing_file_is_an_io_error_at_its_name(tmp_path: Path) -> None:
    name = str(tmp_path / "missing.json")
    with pytest.raises(InputError) as caught:
        read_race(name)
    assert (caught.value.code, caught.value.location) == (ErrorCode.IO, name)


def test_a_path_object_gives_a_printable_file_name_for_open_and_content_errors(tmp_path: Path) -> None:
    path = tmp_path / "race.json"
    with pytest.raises(InputError) as missing:
        read_race(path)
    path.write_bytes(b" ")
    with pytest.raises(InputError) as empty:
        read_race(path)
    for error, code in [(missing.value, ErrorCode.IO), (empty.value, ErrorCode.EMPTY)]:
        assert (error.code, error.location) == (code, str(path))
        assert all(" " <= char <= "~" for char in str(error))


def test_every_code_of_section_3_3_has_its_test() -> None:
    tested = {code for code, _, _ in ONE_FAULT_EACH} | {"E_IO"}
    assert tested == {code.value for code in ErrorCode}


# The rules of section 3.2


@pytest.mark.parametrize(
    ("written", "code"),
    [
        pytest.param("1.0", "E_NUMBER", id="1.0"),
        pytest.param("1e3", "E_NUMBER", id="1e3"),
        pytest.param("10000.0", "E_NUMBER", id="fractional spelling of the reading"),
        pytest.param("1e4", "E_NUMBER", id="exponential spelling of the reading"),
        pytest.param("1E4", "E_NUMBER", id="capital exponent"),
        pytest.param("10000e0", "E_NUMBER", id="exponent 0"),
        pytest.param("1E400", "E_NUMBER", id="1E400"),
        pytest.param("-1E400", "E_NUMBER", id="-1E400"),
        pytest.param("0.5", "E_NUMBER", id="fraction"),
        pytest.param('"10000"', "E_TYPE", id="number in a string"),
        pytest.param("true", "E_TYPE", id="true"),
        pytest.param("false", "E_TYPE", id="false"),
        pytest.param("null", "E_TYPE", id="null"),
        pytest.param("[10000]", "E_TYPE", id="number in a list"),
    ],
)
def test_a_reading_that_is_not_a_plain_integer_is_refused_at_its_path(written: str, code: str) -> None:
    assert refusal(replaced("10000,", written + ",")) == (code, ("observations", 0, "reading"))


@pytest.mark.parametrize("written", ["NaN", "Infinity", "-Infinity"])
def test_nan_and_infinity_are_not_json(written: str) -> None:
    data = replaced("10000,", written + ",")
    assert refusal(data) == ("E_JSON", column_of(written, data))


def test_minus_zero_is_the_integer_zero() -> None:
    read = race_from_bytes(replaced('"error": 1}, {"id": "o2"', '"error": -0}, {"id": "o2"'), NAME)
    assert read.observations[0].error == 0
    assert type(read.observations[0].error) is int


@pytest.mark.parametrize(
    ("data", "code"),
    [
        pytest.param(encoded(section_3()) + b" x", "E_JSON", id="text after the closing brace"),
        pytest.param(encoded(section_3()) + b"{}", "E_JSON", id="second object"),
        pytest.param(encoded(section_3()) + b"\x00", "E_JSON", id="NUL byte after the closing brace"),
        pytest.param(replaced('"A", "B"', '"A", "B\x00"'), "E_JSON", id="NUL byte in a string"),
        pytest.param(replaced('"unit"', '\x00"unit"'), "E_JSON", id="NUL byte between tokens"),
        pytest.param(b"\xef\xbb\xbf" + encoded(section_3()), "E_ENCODING", id="byte order mark"),
        pytest.param(json.dumps(section_3()).encode("utf-16"), "E_ENCODING", id="UTF-16"),
        pytest.param(
            encoded(section_3()).replace(b'"B"]', b'"B\xc0\xaf"]'), "E_ENCODING", id="overlong UTF-8"
        ),
        pytest.param(encoded(section_3()) + b"\xe2\x82", "E_ENCODING", id="truncated UTF-8"),
    ],
)
def test_a_file_that_is_not_strict_json_is_refused(data: bytes, code: str) -> None:
    assert refusal(data)[0] == code


def test_text_after_the_closing_brace_is_refused_where_it_starts() -> None:
    data = encoded(section_3()) + b"\n\n  x"
    assert refusal(data) == ("E_JSON", Position(3, 3))


def test_whitespace_after_the_closing_brace_is_allowed() -> None:
    assert race_from_bytes(encoded(section_3()) + b" \t\r\n", NAME) == photo_finish()


# The limits of section 3.1, each from both sides


def test_the_limits_are_those_of_section_3_1() -> None:
    assert (RACE_FILE_LIMIT, MOST_CLOCKS_AND_EVENTS, MOST_MEASUREMENTS) == (65_536, 64, 256)
    assert LARGEST_RACE_NUMBER == LARGEST


def test_a_file_of_65536_bytes_is_read_and_one_of_65537_is_too_large() -> None:
    assert race_from_bytes(padded(encoded(section_3()), 65_536), NAME) == photo_finish()
    assert refusal(padded(encoded(section_3()), 65_537)) == ("E_TOO_LARGE", NAME)


def test_standard_input_that_does_not_end_is_too_large_after_65537_bytes() -> None:
    stream = io.BytesIO(padded(encoded(section_3()), 10 * RACE_FILE_LIMIT))
    with pytest.raises(InputError) as caught:
        read_race("-", stdin=stream)
    assert (caught.value.code, caught.value.location) == (ErrorCode.TOO_LARGE, "-")
    assert stream.tell() == RACE_FILE_LIMIT + 1


def test_8_levels_pass_the_reading_of_json_and_9_are_too_deep() -> None:
    # A race has 4 levels; the query list is level 2, so 6 more lists inside it reach level 8.
    eight = replaced('["A", "B"]', '[[[[[[["A"]]]]]], "B"]')
    assert refusal(eight) == ("E_TYPE", ("query", 0))
    nine = replaced('["A", "B"]', '[[[[[[[["A"]]]]]]], "B"]')
    assert refusal(nine) == ("E_DEPTH", column_of('["A"]', nine))


def test_64_clocks_plus_events_are_accepted_and_65_are_too_many() -> None:
    assert len(race_from_bytes(encoded(with_clocks(62)), NAME).clocks) == 62
    assert refusal(encoded(with_clocks(63))) == ("E_LIMIT", ("observations", 1, "event"))
    assert len(race_from_bytes(encoded(one_clock_with_events(63)), NAME).events) == 63
    assert refusal(encoded(one_clock_with_events(64))) == ("E_LIMIT", ("observations", 63, "event"))
    assert refusal(encoded(with_clocks(65))) == ("E_LIMIT", ("clocks", 64))


def test_256_measurements_are_accepted_and_257_are_too_many() -> None:
    assert len(race_from_bytes(encoded(one_clock_with_observations(255)), NAME).observations) == 255
    assert refusal(encoded(one_clock_with_observations(256))) == ("E_LIMIT", ("observations", 255))
    assert len(race_from_bytes(encoded(with_syncs(252)), NAME).syncs) == 252
    assert refusal(encoded(with_syncs(253))) == ("E_LIMIT", ("sync", 252))


NUMBER_FIELDS = (
    ("clocks", 0, "correction", 0),
    ("clocks", 0, "correction", 1),
    ("observations", 0, "reading"),
    ("observations", 0, "error"),
    ("sync", 0, "range", 0),
    ("sync", 0, "range", 1),
)


@pytest.mark.parametrize("path", NUMBER_FIELDS, ids=lambda path: ".".join(map(str, path)))
@pytest.mark.parametrize("sign", [1, -1], ids=["positive", "negative"])
def test_the_largest_number_passes_and_one_more_is_out_of_range(
    path: tuple[str | int, ...], sign: int
) -> None:
    try:
        race_from_bytes(setting(sign * LARGEST, *path), NAME)
    except InputError as error:
        # An interval may turn empty or an error negative, which stage 4 refuses; the number itself passed.
        assert error.code is ErrorCode.INTERVAL
    assert refusal(setting(sign * (LARGEST + 1), *path)) == ("E_RANGE", path)


@pytest.mark.parametrize("sign", ["", "-"], ids=["positive", "negative"])
def test_a_number_of_60000_digits_is_out_of_range_at_once(sign: str) -> None:
    data = replaced("10000,", sign + "9" * 60_000 + ",")
    started = time.perf_counter()
    assert refusal(data) == ("E_RANGE", ("observations", 0, "reading"))
    assert time.perf_counter() - started < 1


def test_a_huge_number_with_an_exponent_is_not_an_integer_rather_than_out_of_range() -> None:
    assert refusal(replaced("10000,", "1" * 100 + "e400,")) == ("E_NUMBER", ("observations", 0, "reading"))


# The order of the stages


@pytest.mark.parametrize(
    ("data", "code"),
    [
        pytest.param(padded(b"\xef\xbb\xbf" + encoded(section_3()), 65_537), "E_TOO_LARGE", id="size first"),
        pytest.param(b"\xef\xbb\xbf \n", "E_ENCODING", id="encoding before emptiness"),
        pytest.param(b"\xef\xbb\xbf[" * 9, "E_ENCODING", id="encoding before depth"),
        pytest.param(b"[" * 9 + b"x", "E_DEPTH", id="depth before JSON"),
        pytest.param(
            replaced('"unit": "ms",', '"unit": "ms", "unit": "ms",') + b"x", "E_JSON", id="JSON first"
        ),
        pytest.param(
            replaced('"query"', '"extra": {"a": 1, "a": 2}, "query"'),
            "E_DUPLICATE_KEY",
            id="keys before fields",
        ),
        pytest.param(
            replaced('"version": 1,', '"version": "1", "version": "1",'),
            "E_DUPLICATE_KEY",
            id="keys before types",
        ),
        pytest.param(
            replaced('"clock": "left", "reading": 10000', '"clock": "middle", "reading": 1.5'),
            "E_NUMBER",
            id="values before references",
        ),
        pytest.param(
            replaced('"id": "o2"', '"id": "o 1"').replace(b'"id": "o1"', b'"id": "o 1"'),
            "E_ID",
            id="identifiers before duplicates",
        ),
    ],
)
def test_a_file_with_faults_of_two_stages_reports_the_earlier_stage(data: bytes, code: str) -> None:
    assert refusal(data)[0] == code


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(
            replaced('"query"', '"extra": 1, "query"').replace(b'"version": 1', b'"version": 2'),
            id="unknown field",
        ),
        pytest.param(encoded({"unit": "s", "version": 2}), id="missing fields, version last"),
        pytest.param(encoded({"version": 0, "clocks": 7}), id="version 0"),
        pytest.param(encoded({"version": 2, "unit": 1}), id="unit of the wrong type"),
    ],
)
def test_a_wrong_version_wins_over_every_other_fault_of_the_values(data: bytes) -> None:
    assert refusal(data) == ("E_VERSION", ("version",))


@pytest.mark.parametrize(
    ("value", "code"),
    [
        pytest.param("1", "E_TYPE", id="in a string"),
        pytest.param(True, "E_TYPE", id="true"),
        pytest.param(None, "E_TYPE", id="null"),
        pytest.param(1.0, "E_NUMBER", id="1.0"),
        pytest.param(LARGEST + 1, "E_RANGE", id="out of range"),
        pytest.param(-1, "E_VERSION", id="-1"),
    ],
)
def test_a_version_that_is_not_the_integer_1_is_refused_at_the_version(value: object, code: str) -> None:
    assert refusal(setting(value, "version")) == (code, ("version",))


def test_a_missing_version_is_a_missing_field_before_anything_else() -> None:
    document = section_3()
    del document["version"]
    document["extra"] = 1
    assert refusal(encoded(document)) == ("E_FIELD", ("version",))


@pytest.mark.parametrize(
    ("value", "code"),
    [
        pytest.param("s", "E_UNIT", id="seconds"),
        pytest.param("MS", "E_UNIT", id="capitals"),
        pytest.param("ms ", "E_UNIT", id="trailing space"),
        pytest.param("", "E_UNIT", id="empty"),
        pytest.param(1, "E_TYPE", id="number"),
        pytest.param(None, "E_TYPE", id="null"),
        pytest.param(["ms"], "E_TYPE", id="list"),
    ],
)
def test_a_unit_other_than_ms_is_refused_at_the_unit(value: object, code: str) -> None:
    assert refusal(setting(value, "unit")) == (code, ("unit",))


def test_the_same_faults_give_the_same_error_whatever_the_order_of_the_keys() -> None:
    document = section_3()
    document["unit"] = "s"
    document["clocks"] = {}
    document["extra"] = 1
    reordered = {key: document[key] for key in reversed(document)}
    assert refusal(encoded(document)) == refusal(encoded(reordered)) == ("E_FIELD", ("extra",))
    del document["extra"], reordered["extra"]
    assert refusal(encoded(document)) == refusal(encoded(reordered)) == ("E_UNIT", ("unit",))


def test_within_one_object_a_missing_field_is_reported_before_an_unknown_one() -> None:
    document = section_3()
    document["observations"][1]["colour"] = "red"
    del document["observations"][1]["error"]
    assert refusal(encoded(document)) == ("E_FIELD", ("observations", 1, "error"))


def test_a_duplicate_identifier_is_reported_before_too_many_measurements() -> None:
    document = one_clock_with_observations(257)
    document["observations"][1]["id"] = "o0"
    assert refusal(encoded(document)) == ("E_DUPLICATE_ID", ("observations", 1, "id"))


def test_too_many_measurements_are_reported_before_an_empty_interval() -> None:
    document = one_clock_with_observations(257)
    document["clocks"][0]["correction"] = [1, 0]
    assert refusal(encoded(document)) == ("E_LIMIT", ("observations", 255))


# Shapes


@pytest.mark.parametrize(
    ("data", "code", "location"),
    [
        pytest.param(b"[]", "E_TYPE", (), id="list at the top"),
        pytest.param(b'"race"', "E_TYPE", (), id="string at the top"),
        pytest.param(b"null", "E_TYPE", (), id="null at the top"),
        pytest.param(b"{}", "E_FIELD", ("version",), id="empty object"),
        pytest.param(b'{"version": 1}', "E_FIELD", ("unit",), id="version only"),
        pytest.param(setting(1, "extra"), "E_FIELD", ("extra",), id="unknown field at the top"),
        pytest.param(
            setting("x", "clocks", 0, "colour"), "E_FIELD", ("clocks", 0, "colour"), id="in a clock"
        ),
        pytest.param(
            without("observations", 1, "error"), "E_FIELD", ("observations", 1, "error"), id="error"
        ),
        pytest.param(without("sync", 0, "from"), "E_FIELD", ("sync", 0, "from"), id="from"),
        pytest.param(setting({}, "clocks"), "E_TYPE", ("clocks",), id="clocks as an object"),
        pytest.param(setting(["left"], "clocks"), "E_TYPE", ("clocks", 0), id="clock as a string"),
        pytest.param(setting(None, "observations", 0), "E_TYPE", ("observations", 0), id="null observation"),
        pytest.param(
            setting([1, 2, 3], "clocks", 0, "correction"), "E_TYPE", ("clocks", 0, "correction"), id="3"
        ),
        pytest.param(setting([1], "sync", 0, "range"), "E_TYPE", ("sync", 0, "range"), id="range of one"),
        pytest.param(
            setting({"lo": 1}, "sync", 0, "range"), "E_TYPE", ("sync", 0, "range"), id="range object"
        ),
        pytest.param(setting(["A"], "query"), "E_TYPE", ("query",), id="query of one"),
        pytest.param(setting(["A", "B", "C"], "query"), "E_TYPE", ("query",), id="query of three"),
        pytest.param(setting("A,B", "query"), "E_TYPE", ("query",), id="query as a string"),
        pytest.param(setting(1, "clocks", 0, "id"), "E_TYPE", ("clocks", 0, "id"), id="id as a number"),
        pytest.param(setting(None, "query", 1), "E_TYPE", ("query", 1), id="null event"),
    ],
)
def test_a_file_of_the_wrong_shape_is_refused_where_it_goes_wrong(
    data: bytes, code: str, location: object
) -> None:
    assert refusal(data) == (code, location)


# Identifiers


INVALID_IDENTIFIERS = [
    pytest.param("", id="empty"),
    pytest.param("a" * 65, id="65 characters"),
    pytest.param("a b", id="space"),
    pytest.param("-a", id="leading dash"),
    pytest.param("_a", id="leading underscore"),
    pytest.param(".a", id="leading dot"),
    pytest.param("\u0430", id="Cyrillic a"),
    pytest.param("\u0421\u0430t", id="Cyrillic letters in a Latin word"),
    pytest.param("\uff21", id="full-width A"),
    pytest.param("\uff11", id="full-width 1"),
    pytest.param("a\u200b", id="zero-width space"),
    pytest.param("\u212a", id="Kelvin sign"),
    pytest.param("\u00e9", id="accented letter"),
    pytest.param("a\n", id="line feed at the end"),
    pytest.param("a\x00", id="NUL"),
    pytest.param("a/b", id="slash"),
    pytest.param("a:b", id="colon"),
    pytest.param("\ud800", id="lone surrogate"),
    pytest.param("\x1b[31m", id="terminal control sequence"),
]


@pytest.mark.parametrize("identifier", INVALID_IDENTIFIERS)
def test_a_malformed_identifier_is_refused(identifier: str) -> None:
    assert refusal(setting(identifier, "observations", 0, "id")) == ("E_ID", ("observations", 0, "id"))


@pytest.mark.parametrize("path", IDENTIFIER_FIELDS, ids=lambda path: ".".join(map(str, path)))
def test_every_identifier_field_is_checked(path: tuple[str | int, ...]) -> None:
    assert refusal(setting("a b", *path)) == ("E_ID", path)


@pytest.mark.parametrize("identifier", ["a", "Z", "0", "9lives", "a" * 64, "a.b-c_d", "x..", "1-", "A_"])
def test_a_well_formed_identifier_is_accepted_for_clocks_events_and_measurements(identifier: str) -> None:
    text = encoded(section_3()).decode("ascii")
    for old in ('"left"', '"A"', '"o1"', '"s1"'):
        renamed = text.replace(old, json.dumps(identifier))
        read = race_from_bytes(renamed.encode("ascii"), NAME)
        assert identifier in (read.clocks[0].id, read.query.first, read.observations[0].id, read.syncs[0].id)


def test_identifiers_are_case_sensitive_and_unique_only_within_their_list() -> None:
    document = section_3()
    document["clocks"].append({"id": "Left", "correction": [0, 0]})
    document["observations"][0]["id"] = "left"
    document["sync"][0]["id"] = "left"
    read = race_from_bytes(encoded(document), NAME)
    assert [one.id for one in read.clocks] == ["left", "right", "Left"]


@pytest.mark.parametrize(
    ("data", "name"),
    [
        pytest.param(setting(1, "\x1b]0;owned\x07\ud800" + "k" * 100), NAME, id="key"),
        pytest.param(b"", "\x1b[2J\ud800" + "k" * 100, id="file name"),
    ],
)
def test_a_message_about_input_text_is_printable_ascii_and_cut(data: bytes, name: str) -> None:
    with pytest.raises(InputError) as caught:
        race_from_bytes(data, name)
    message = str(caught.value)
    assert all(" " <= char <= "~" for char in message)
    assert "k" * 38 not in message


# The boundary between the reader and the model


RULE_FILES = [
    (RaceRule.DUPLICATE_ID, setting({"id": "left", "correction": [0, 0]}, "clocks", 1), ("clocks", 1, "id")),
    (RaceRule.DUPLICATE_ID, setting("o1", "observations", 1, "id"), ("observations", 1, "id")),
    (RaceRule.DUPLICATE_ID, encoded(with_syncs(2)).replace(b'"s1"', b'"s0"'), ("sync", 1, "id")),
    (RaceRule.INTERVAL, setting([3, 2], "clocks", 1, "correction"), ("clocks", 1, "correction")),
    (RaceRule.INTERVAL, setting(-1, "observations", 1, "error"), ("observations", 1, "error")),
    (RaceRule.INTERVAL, setting([1, -1], "sync", 0, "range"), ("sync", 0, "range")),
    (RaceRule.REFERENCE, setting("middle", "observations", 1, "clock"), ("observations", 1, "clock")),
    (RaceRule.REFERENCE, setting("middle", "sync", 0, "from"), ("sync", 0, "from")),
    (RaceRule.REFERENCE, setting("middle", "sync", 0, "to"), ("sync", 0, "to")),
    (RaceRule.REFERENCE, setting("C", "query", 1), ("query", 1)),
    (RaceRule.REFERENCE, setting("left", "query", 0), ("query", 0)),
    (RaceRule.SYNC, setting("right", "sync", 0, "from"), ("sync", 0, "to")),
    (RaceRule.QUERY, setting(["B", "B"], "query"), ("query", 1)),
]


@pytest.mark.parametrize(
    ("rule", "data", "location"),
    RULE_FILES,
    ids=[f"{rule.value} at {'.'.join(map(str, location))}" for rule, _, location in RULE_FILES],
)
def test_every_rule_of_the_race_is_refused_from_a_file_with_its_code_and_path(
    rule: RaceRule, data: bytes, location: tuple[str | int, ...]
) -> None:
    assert refusal(data) == ("E_" + rule.value, location)


def test_every_rule_of_the_race_is_reachable_from_a_file() -> None:
    assert {rule for rule, _, _ in RULE_FILES} == set(RaceRule)


def test_the_model_receives_exact_integers_and_strings() -> None:
    read = race_from_bytes(encoded(section_3()), NAME)
    assert all(type(one.id) is str and type(one.correction.lo) is int for one in read.clocks)
    assert all(type(one.reading) is int and type(one.event) is str for one in read.observations)


def test_a_race_built_by_hand_and_one_read_from_a_file_are_equal() -> None:
    document = section_3()
    document["observations"].append({"id": "f", "event": "F", "clock": "right", "reading": 7, "error": 0})
    expected = race(
        [clock("left", -2, 2), clock("right", -2, 2)],
        [
            observation("o1", "A", "left", 10000, 1),
            observation("o2", "B", "right", 10005, 1),
            observation("f", "F", "right", 7, 0),
        ],
        [sync("s1", "left", "right", -4, 4)],
    )
    assert race_from_bytes(encoded(document), NAME) == expected


# Random damage


def assert_race_or_input_error(data: bytes) -> None:
    started = time.perf_counter_ns()
    try:
        result = race_from_bytes(data, NAME)
    except InputError as error:
        assert isinstance(error.code, ErrorCode)
        assert all(" " <= char <= "~" for char in str(error))
    else:
        assert isinstance(result, Race)
    assert time.perf_counter_ns() - started < 1_000_000_000


@REPRODUCIBLE
@given(race_files(), st.data())
def test_changed_dropped_inserted_and_repeated_bytes_give_a_race_or_input_error_within_a_second(
    race_file: RaceFile, data: st.DataObject
) -> None:
    original = encoded(race_file)
    start = data.draw(st.integers(0, len(original) - 1))
    end = data.draw(st.integers(start + 1, len(original)))
    changed = original[start] ^ data.draw(st.integers(1, 255))
    extra = data.draw(st.binary(min_size=1, max_size=32))
    assert_race_or_input_error(original[:start] + bytes([changed]) + original[start + 1 :])
    assert_race_or_input_error(original[:start] + original[end:])
    assert_race_or_input_error(original[:start] + extra + original[start:])
    assert_race_or_input_error(original[:end] + original[start:end] + original[end:])


@REPRODUCIBLE
@given(st.text())
def test_random_text_gives_a_race_or_input_error_within_a_second(text: str) -> None:
    assert_race_or_input_error(text.encode("utf-8"))


@REPRODUCIBLE
@given(
    st.recursive(
        st.none() | st.booleans() | st.integers() | st.text(),
        lambda value: st.lists(value, max_size=5) | st.dictionaries(st.text(), value, max_size=5),
        max_leaves=24,
    )
)
def test_random_json_gives_a_race_or_input_error_within_a_second(value: object) -> None:
    assert_race_or_input_error(encoded(value))
