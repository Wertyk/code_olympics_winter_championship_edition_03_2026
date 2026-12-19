"""The input error of SPEC.md section 3.3: `error[CODE] LOCATION: explanation`, with input text escaped to
ASCII and cut to 40 characters."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from finishproof.adapters.input_error import TEXT_LIMIT, ErrorCode, InputError, Position, escaped

REPRODUCIBLE = settings(derandomize=True, database=None, deadline=None, max_examples=300)

SECTION_3_3_CODES = (
    "E_IO E_TOO_LARGE E_ENCODING E_EMPTY E_DEPTH E_JSON E_DUPLICATE_KEY E_FIELD E_TYPE E_NUMBER E_RANGE "
    "E_VERSION E_UNIT E_ID E_DUPLICATE_ID E_LIMIT E_INTERVAL E_REFERENCE E_SYNC E_QUERY"
).split()


def is_printable_ascii(text: str) -> bool:
    return all(" " <= char <= "~" for char in text)


def test_the_codes_are_exactly_those_of_section_3_3() -> None:
    assert [code.value for code in ErrorCode] == SECTION_3_3_CODES


@pytest.mark.parametrize(
    ("location", "shown"),
    [
        pytest.param((), "$", id="the document"),
        pytest.param(("clocks", 0, "id"), "$.clocks[0].id", id="section 3.3 example"),
        pytest.param(("query", 1), "$.query[1]", id="list index"),
        pytest.param((3, 0), "$[3][0]", id="lists in lists"),
        pytest.param(("scenarios", "lower", "times", "A"), "$.scenarios.lower.times.A", id="identifier key"),
        pytest.param(("times", "o-1"), '$.times["o-1"]', id="key with a dash"),
        pytest.param(("times", "a.b"), '$.times["a.b"]', id="key with a dot is not two keys"),
        pytest.param(("1st",), '$["1st"]', id="key starting with a digit"),
        pytest.param(("",), '$[""]', id="empty key"),
        pytest.param(('say "hi"',), '$["say \\"hi\\""]', id="quote in a key"),
    ],
)
def test_a_json_path_is_shown_from_the_document_root(location: tuple[str | int, ...], shown: str) -> None:
    error = InputError(ErrorCode.FIELD, location, "unknown field")
    assert str(error) == f"error[E_FIELD] {shown}: unknown field"


def test_a_line_and_a_column_are_shown_with_both_numbers() -> None:
    error = InputError(ErrorCode.JSON, Position(3, 14), "expected a value")
    assert str(error).startswith("error[E_JSON] line 3, column 14: ")


def test_a_file_name_is_shown_as_it_is_when_it_is_plain() -> None:
    error = InputError(ErrorCode.EMPTY, "races/final.json", "nothing but whitespace")
    assert str(error).startswith("error[E_EMPTY] races/final.json: ")


def test_the_error_keeps_code_location_and_explanation() -> None:
    error = InputError(ErrorCode.RANGE, ("gap", 0), "too large")
    assert (error.code, error.location, error.explanation) == (ErrorCode.RANGE, ("gap", 0), "too large")


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        pytest.param("plain-name_1.json", "plain-name_1.json", id="plain"),
        pytest.param("\x1b[2J", "\\x1b[2J", id="terminal control sequence"),
        pytest.param("a\nb\r\tc", "a\\x0ab\\x0d\\x09c", id="line breaks and tab"),
        pytest.param("\x00\x7f", "\\x00\\x7f", id="NUL and DEL"),
        pytest.param("back\\slash", "back\\\\slash", id="backslash"),
        pytest.param('"', '\\"', id="quote"),
        pytest.param("\u00e9", "\\xe9", id="latin letter"),
        pytest.param("\u0430", "\\u0430", id="Cyrillic letter"),
        pytest.param("\ud800", "\\ud800", id="lone surrogate"),
        pytest.param("\udcff", "\\udcff", id="undecodable byte of a file name"),
        pytest.param("\U0001f600", "\\U0001f600", id="outside the basic plane"),
        pytest.param("\u202e", "\\u202e", id="right-to-left override"),
    ],
)
def test_input_text_is_escaped_to_printable_ascii(text: str, shown: str) -> None:
    assert escaped(text) == shown


def test_text_of_exactly_the_limit_is_not_cut() -> None:
    assert escaped("a" * TEXT_LIMIT) == "a" * TEXT_LIMIT


def test_longer_text_is_cut_to_the_limit_and_marked() -> None:
    assert TEXT_LIMIT == 40
    shown = escaped("a" * (TEXT_LIMIT + 1))
    assert len(shown) == TEXT_LIMIT
    assert shown == "a" * (TEXT_LIMIT - 3) + "..."


def test_an_escape_is_never_cut_in_half() -> None:
    shown = escaped("a" * 34 + "\u0430" * 5)
    assert shown == "a" * 34 + "..."


def test_a_huge_text_is_cut_without_escaping_all_of_it() -> None:
    assert len(escaped("\x1b" * 10_000_000)) <= TEXT_LIMIT


def test_a_long_key_is_cut_in_the_path_and_the_rest_of_the_path_stays() -> None:
    error = InputError(ErrorCode.FIELD, ("clocks", 0, "k" * 1000), "unknown field")
    message = str(error)
    assert message.startswith('error[E_FIELD] $.clocks[0]["' + "k" * 37 + '..."]: ')
    assert "k" * 38 not in message


def test_a_long_file_name_keeps_its_end_within_the_limit() -> None:
    message = str(InputError(ErrorCode.IO, "d/" * 500 + "race.json", "no such file"))
    assert message.startswith("error[E_IO] ..." + "d/" * 14 + "race.json: ")


def test_the_start_of_a_shortened_file_name_is_a_complete_escape() -> None:
    tail = "a" * 31
    name = "prefix" + "\u2603" + tail
    message = str(InputError(ErrorCode.IO, name, "no such file"))
    assert message.startswith("error[E_IO] ...\\u2603" + tail + ": ")
    message = str(InputError(ErrorCode.IO, name + "b", "no such file"))
    assert message.startswith("error[E_IO] ..." + tail + "b: ")


@REPRODUCIBLE
@given(st.text(), st.text())
def test_every_message_is_printable_ascii_whatever_the_key_and_the_file_name(key: str, name: str) -> None:
    for error in (
        InputError(ErrorCode.DUPLICATE_KEY, ("observations", 2, key), "key appears twice in one object"),
        InputError(ErrorCode.IO, name, "no such file"),
    ):
        message = str(error)
        assert is_printable_ascii(message)
        assert message.startswith(f"error[{error.code.value}] ")


@REPRODUCIBLE
@given(st.text(alphabet=st.characters(exclude_categories=()), max_size=200))
def test_escaped_text_is_printable_ascii_and_never_longer_than_the_limit(text: str) -> None:
    shown = escaped(text)
    assert is_printable_ascii(shown)
    assert len(shown) <= TEXT_LIMIT
