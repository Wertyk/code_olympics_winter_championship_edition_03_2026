"""Strict JSON: stages 1 and 2 of SPEC.md section 3.3, and the rules of section 3.2 that belong to them.

Positions are lines and columns counted from 1; a column counts characters, not bytes.
"""

from __future__ import annotations

import io
import json
import os
import select
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from finishproof.adapters.input_error import ErrorCode, InputError, Position
from finishproof.adapters.strict_json import DEEPEST_NESTING, JsonNumber, JsonValue, parse_json, read_input

ROOT = Path(__file__).resolve().parents[2]
REPRODUCIBLE = settings(derandomize=True, database=None, deadline=None, max_examples=300)
NAME = "doc.json"
LIMIT = 1000


def parsed(text: str | bytes, limit: int = LIMIT) -> JsonValue:
    data = text.encode("utf-8") if isinstance(text, str) else text
    return parse_json(data, NAME, limit)


def refusal(text: str | bytes, limit: int = LIMIT) -> tuple[str, object]:
    with pytest.raises(InputError) as caught:
        parsed(text, limit)
    return caught.value.code.value, caught.value.location


# Reading


def test_a_file_is_read_whole_when_it_is_within_the_limit(tmp_path: Path) -> None:
    path = tmp_path / "race.json"
    path.write_bytes(b"x" * 100)
    assert read_input(str(path), 100) == b"x" * 100


def test_no_more_than_one_byte_beyond_the_limit_is_read_from_a_stream() -> None:
    stream = io.BytesIO(b"x" * 10_000)
    assert read_input("-", 100, stdin=stream) == b"x" * 101
    assert stream.tell() == 101


def test_buffered_standard_input_does_not_read_ahead_past_the_extra_byte() -> None:
    raw = io.BytesIO(b"x" * 10_000)
    with io.BufferedReader(raw) as stream:
        assert read_input("-", 100, stdin=stream) == b"x" * 101
        assert raw.tell() == 101


def test_standard_input_keeps_bytes_already_in_the_read_buffer() -> None:
    with io.BufferedReader(io.BytesIO(b"x[1]")) as stream:
        assert stream.read(1) == b"x"
        assert read_input("-", 100, stdin=stream) == b"[1]"


@pytest.mark.parametrize("size", [99, 100, 101, 1000])
def test_short_reads_stop_only_at_eof_or_one_byte_beyond_the_limit(size: int) -> None:
    class ShortReads(io.RawIOBase):
        def read(self, size: int = -1) -> bytes:
            return source.read(min(size, 7))

    source = io.BytesIO(b"x" * size)
    assert read_input("-", 100, stdin=ShortReads()) == b"x" * min(size, 101)
    assert source.tell() == min(size, 101)


def test_closed_standard_input_is_an_io_error() -> None:
    stream = io.BytesIO()
    stream.close()
    with pytest.raises(InputError) as caught:
        read_input("-", 100, stdin=stream)
    assert (caught.value.code, caught.value.location) == (ErrorCode.IO, "-")


def test_a_dash_reads_standard_input() -> None:
    assert read_input("-", 100, stdin=io.BytesIO(b"[1]")) == b"[1]"


def test_missing_standard_input_is_an_io_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", None)
    with pytest.raises(InputError) as caught:
        read_input("-", 100)
    assert (caught.value.code, caught.value.location) == (ErrorCode.IO, "-")


def test_a_stream_that_fails_is_an_io_error() -> None:
    class Failing(io.RawIOBase):
        def readable(self) -> bool:
            return True

        def readinto(self, buffer: Any) -> int:
            raise OSError(5, "Input/output error")

    with pytest.raises(InputError) as caught:
        read_input("-", 100, stdin=io.BufferedReader(Failing()))
    assert (caught.value.code, caught.value.location) == (ErrorCode.IO, "-")


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("missing.json", id="missing file"),
        pytest.param("", id="empty name"),
        pytest.param("missing/dir/race.json", id="missing directory"),
        pytest.param("nul\x00in name", id="NUL in the name"),
        pytest.param("\ud800", id="lone surrogate in the name"),
    ],
)
def test_a_file_that_cannot_be_opened_is_an_io_error_at_its_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.chdir(tmp_path)
    with pytest.raises(InputError) as caught:
        read_input(name, 100)
    assert (caught.value.code, caught.value.location) == (ErrorCode.IO, name)


def test_a_directory_is_an_io_error(tmp_path: Path) -> None:
    with pytest.raises(InputError) as caught:
        read_input(str(tmp_path), 100)
    assert (caught.value.code, caught.value.location) == (ErrorCode.IO, str(tmp_path))


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs POSIX permissions that bind the user")
def test_a_file_without_permission_is_an_io_error(tmp_path: Path) -> None:
    path = tmp_path / "secret.json"
    path.write_bytes(b"{}")
    path.chmod(0)
    try:
        with pytest.raises(InputError) as caught:
            read_input(str(path), 100)
    finally:
        path.chmod(0o600)
    assert caught.value.code is ErrorCode.IO


CHILD = """
import sys
from finishproof.adapters.input_error import InputError
from finishproof.adapters.strict_json import parse_json, read_input
try:
    parse_json(read_input(sys.argv[1], 1000), sys.argv[1], 1000)
except InputError as error:
    print(error.code.value)
"""


def code_in_child(name: str, timeout: int = 20) -> str:
    """The code of the error, from a separate process that is stopped if it hangs."""
    environment = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    completed = subprocess.run(
        [sys.executable, "-c", CHILD, name], env=environment, capture_output=True, text=True, timeout=timeout
    )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout.strip()


@pytest.mark.parametrize("device", ["/dev/zero", "/dev/urandom"])
def test_a_special_file_that_never_ends_is_too_large_and_not_a_hang(device: str) -> None:
    if not os.path.exists(device):
        pytest.skip(f"{device} does not exist here")
    assert code_in_child(device) == "E_TOO_LARGE"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
def test_a_named_pipe_that_nobody_writes_is_empty_and_not_a_hang(tmp_path: Path) -> None:
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    assert code_in_child(str(pipe)) == "E_EMPTY"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
def test_a_named_pipe_waits_for_the_second_half_of_the_document(tmp_path: Path) -> None:
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    # Keep a reader open so the writer can connect before the child starts.
    reader = os.open(pipe, os.O_RDONLY | os.O_NONBLOCK)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            with pipe.open("wb", buffering=0) as writer:
                writer.write(b'{"x"')
                result = pool.submit(code_in_child, str(pipe), timeout=5)
                select.poll().poll(300)
                writer.write(b':42}')
            assert result.result() == ""
    finally:
        os.close(reader)


# Stage 1: size, encoding, emptiness


def test_a_file_exactly_at_the_limit_is_accepted_and_one_byte_more_is_too_large() -> None:
    at_limit = b"[" + b" " * (LIMIT - 2) + b"]"
    assert parsed(at_limit) == []
    assert refusal(at_limit + b" ") == ("E_TOO_LARGE", NAME)


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"\xef\xbb\xbf[1]", id="byte order mark"),
        pytest.param(b"\xef\xbb\xbf", id="byte order mark alone"),
        pytest.param(b"\xef\xbb\xbf   ", id="byte order mark and whitespace"),
        pytest.param("[1]".encode("utf-16"), id="UTF-16 with its byte order mark"),
        pytest.param("[1]".encode("utf-32"), id="UTF-32 with its byte order mark"),
        pytest.param(b'["\xc0\xaf"]', id="overlong UTF-8 sequence"),
        pytest.param(b'["\xe0\x80\xaf"]', id="overlong three-byte sequence"),
        pytest.param(b'["\xe2\x82"]', id="truncated sequence in a string"),
        pytest.param(b'["a"]\xe2\x82', id="truncated sequence at the end"),
        pytest.param(b'["\xed\xa0\x80"]', id="encoded surrogate"),
        pytest.param(b'["\xf4\x90\x80\x80"]', id="beyond U+10FFFF"),
        pytest.param(b'["\x80"]', id="lone continuation byte"),
        pytest.param(b'["\xff"]', id="byte 0xFF"),
        pytest.param(b'["\xe9"]', id="Latin-1"),
    ],
)
def test_text_that_is_not_utf8_without_byte_order_mark_is_an_encoding_error(data: bytes) -> None:
    assert refusal(data) == ("E_ENCODING", NAME)


def test_utf16_without_byte_order_mark_is_valid_utf8_with_nul_bytes_and_so_not_json() -> None:
    assert refusal("[1]".encode("utf-16-le")) == ("E_JSON", Position(1, 2))


@pytest.mark.parametrize("data", [b"", b" ", b"\n", b" \t\r\n \n"], ids=["nothing", "space", "LF", "mixed"])
def test_nothing_but_whitespace_is_empty(data: bytes) -> None:
    assert refusal(data) == ("E_EMPTY", NAME)


@pytest.mark.parametrize(
    "text", ["\f", "\u00a0", "\v", "\u2028", "\u3000"], ids=["form feed", "NBSP", "VT", "LS", "ideographic"]
)
def test_whitespace_that_json_does_not_know_is_not_empty_but_not_json(text: str) -> None:
    assert refusal(text) == ("E_JSON", Position(1, 1))


def test_a_valid_document_may_be_surrounded_by_json_whitespace() -> None:
    assert parsed(" \t\r\n[1]\r\n\t ") == [JsonNumber("1")]


# Stage 1: nesting


def nested_lists(levels: int) -> str:
    return "[" * levels + "]" * levels


def nested_objects(levels: int) -> str:
    return '{"a":' * (levels - 1) + "{}" + "}" * (levels - 1)


def test_the_limit_of_nesting_is_8() -> None:
    assert DEEPEST_NESTING == 8


@pytest.mark.parametrize(
    ("nested", "ninth_opening"), [(nested_lists, 9), (nested_objects, 41)], ids=["lists", "objects"]
)
def test_8_levels_are_accepted_and_9_are_too_deep_at_the_ninth_opening(
    nested: Any, ninth_opening: int
) -> None:
    parsed(nested(8))
    assert refusal(nested(9)) == ("E_DEPTH", Position(1, ninth_opening))


def test_an_empty_list_or_object_counts_as_a_level() -> None:
    assert refusal('{"a": [[[[[[[{}]]]]]]]}') == ("E_DEPTH", Position(1, 14))


def test_the_depth_is_measured_on_the_line_of_the_opening() -> None:
    assert refusal('{"a":\n  [[[[[[[\n  [[\n') == ("E_DEPTH", Position(3, 3))


@pytest.mark.parametrize(
    "text",
    [
        '["[[[[[[[[[[[[[["]',
        '{"{{{{{{{{{{": "]]]]]]]]]]]"}',
        '["\\"[[[[[[[[[[[[[["]',
        '["\\\\", [[[[[[["\\\\[[[[[[[[[["]]]]]]]]',
    ],
    ids=["in a string", "in a key", "after an escaped quote", "after an escaped backslash"],
)
def test_brackets_in_strings_do_not_count(text: str) -> None:
    parsed(text)


@pytest.mark.parametrize(
    "text",
    ["[" * 100_000, '{"a":' * 100_000, "[" * 9 + "x", "x" + "[" * 9, "[" * 9 + '"unterminated'],
    ids=["deep lists", "deep objects", "invalid after", "invalid before", "unterminated string"],
)
def test_too_deep_is_found_before_anything_else_that_is_wrong_with_the_json(text: str) -> None:
    code, location = refusal(text, limit=10**6)
    assert code == "E_DEPTH"
    assert isinstance(location, Position)


def test_a_closing_bracket_without_opening_does_not_hide_depth() -> None:
    assert refusal("]]]]" + "[" * 9)[0] == "E_DEPTH"


# Stage 1: JSON grammar


@pytest.mark.parametrize(
    ("text", "column"),
    [
        pytest.param('{"a": 1} x', 10, id="text after the closing brace"),
        pytest.param("{} {}", 4, id="two documents"),
        pytest.param("[1,]", 4, id="trailing comma in a list"),
        pytest.param('{"a": 1,}', 9, id="trailing comma in an object"),
        pytest.param('{"a" 1}', 6, id="no colon"),
        pytest.param("{'a': 1}", 2, id="single quotes"),
        pytest.param("{a: 1}", 2, id="key without quotes"),
        pytest.param('{1: "a"}', 2, id="number as a key"),
        pytest.param("[1 2]", 4, id="no comma"),
        pytest.param("[NaN]", 2, id="NaN"),
        pytest.param("[Infinity]", 2, id="Infinity"),
        pytest.param("[-Infinity]", 2, id="minus Infinity"),
        pytest.param("[01]", 3, id="leading zero"),
        pytest.param("[-01]", 4, id="leading zero after minus"),
        pytest.param("[+1]", 2, id="plus sign"),
        pytest.param("[.5]", 2, id="fraction without integer part"),
        pytest.param("[1.]", 3, id="fraction without digits"),
        pytest.param("[1e]", 3, id="exponent without digits"),
        pytest.param("[-]", 2, id="lone minus"),
        pytest.param("[0x10]", 3, id="hexadecimal"),
        pytest.param("[1_000]", 3, id="underscore"),
        pytest.param("[\u0661]", 2, id="Arabic-Indic digit"),
        pytest.param("[\uff11]", 2, id="full-width digit"),
        pytest.param("[True]", 2, id="capital True"),
        pytest.param("[nul]", 2, id="cut literal"),
        pytest.param("[1,\x00 2]", 4, id="NUL byte between values"),
        pytest.param('["a\x00"]', 4, id="NUL byte in a string"),
        pytest.param('["a\nb"]', 4, id="raw line feed in a string"),
        pytest.param('["a\tb"]', 4, id="raw tab in a string"),
        pytest.param('["\\x41"]', 3, id="unknown escape"),
        pytest.param('["\\u12"]', 3, id="short unicode escape"),
        pytest.param('["\\u12G4"]', 3, id="unicode escape with a non-hex digit"),
        pytest.param('["\\u\uff11234"]', 3, id="unicode escape with a full-width digit"),
        pytest.param('["\\', 3, id="backslash at the end"),
        pytest.param('["abc', 2, id="unterminated string"),
        pytest.param("[1,", 4, id="end after a comma"),
        pytest.param('{"a":', 6, id="end after a colon"),
        pytest.param("[1, 2", 6, id="unclosed list"),
        pytest.param("[1}", 3, id="mismatched bracket"),
        pytest.param("]", 1, id="closing bracket alone"),
        pytest.param("// comment\n{}", 1, id="comment"),
        pytest.param("{}\x00", 3, id="NUL byte after the document"),
        pytest.param("\u00e9", 1, id="letter"),
    ],
)
def test_text_that_is_not_json_is_refused_at_its_line_and_column(text: str, column: int) -> None:
    assert refusal(text) == ("E_JSON", Position(1, column))


def test_a_line_and_column_count_line_feeds_and_characters() -> None:
    assert refusal('{\n  "\u00e9\u00e9": tru\n}') == ("E_JSON", Position(2, 9))
    assert refusal("{\r\n  1}") == ("E_JSON", Position(2, 3))


@pytest.mark.parametrize("end", ["\r", "\n", "\r\n"], ids=["CR", "LF", "CRLF"])
def test_each_line_ending_starts_a_new_line_for_json_and_depth_errors(end: str) -> None:
    assert refusal(f'{{{end}  "\u00e9": ?}}') == ("E_JSON", Position(2, 8))
    assert refusal("[" * 8 + end + "  [") == ("E_DEPTH", Position(2, 3))


def test_mixed_line_endings_count_once_each_even_at_the_end_of_input() -> None:
    assert refusal("[\r\n \n \r\r\n\r") == ("E_JSON", Position(6, 1))


# Stage 2: repeated keys


@pytest.mark.parametrize(
    ("text", "path"),
    [
        pytest.param('{"a": 1, "a": 1}', ("a",), id="at the top"),
        pytest.param('{"a": 1, "b": 2, "a": 3}', ("a",), id="not next to each other"),
        pytest.param('[{"x": 1}, {"x": 1, "x": 2}]', (1, "x"), id="in a list"),
        pytest.param('{"a": {"b": [0, {"c": 1, "c": 2}]}}', ("a", "b", 1, "c"), id="deep"),
        pytest.param('{"a": 1, "\\u0061": 2}', ("a",), id="written with an escape"),
        pytest.param('{"\\ud83d\\ude00": 1, "\U0001f600": 2}', ("\U0001f600",), id="surrogate pair"),
        pytest.param('{"\\ud800": 1, "\\ud800": 2}', ("\ud800",), id="lone surrogate"),
        pytest.param('{"": 1, "": 2}', ("",), id="empty key"),
        pytest.param('{"a": {"x": 1, "x": 2}, "a": 3}', ("a", "x"), id="inner repetition comes first"),
        pytest.param('{"a": 1, "a": {"x": 1, "x": 2}}', ("a",), id="outer repetition comes first"),
    ],
)
def test_a_key_that_appears_twice_in_one_object_is_refused_at_its_path(text: str, path: tuple[Any]) -> None:
    assert refusal(text) == ("E_DUPLICATE_KEY", path)


def test_the_same_key_in_different_objects_and_keys_in_other_case_are_not_repeated() -> None:
    assert parsed('[{"a": 1}, {"a": 2, "A": 3}]') == [
        {"a": JsonNumber("1")},
        {"a": JsonNumber("2"), "A": JsonNumber("3")},
    ]


def test_invalid_json_after_a_repeated_key_is_reported_first() -> None:
    assert refusal('{"a": 1, "a": 2} x') == ("E_JSON", Position(1, 18))


def test_a_repeated_key_message_survives_a_lone_surrogate() -> None:
    with pytest.raises(InputError) as caught:
        parsed('{"\\ud800\\u001b": 1, "\\ud800\\u001b": 2}')
    assert str(caught.value).startswith('error[E_DUPLICATE_KEY] $["\\ud800\\x1b"]: ')


# The tree


def test_numbers_are_kept_as_written() -> None:
    text = "[0, -0, 12, -12, 1.0, 1e3, 1E400, -1.5e-7, 10000000000001]"
    written = ("0", "-0", "12", "-12", "1.0", "1e3", "1E400", "-1.5e-7", "10000000000001")
    assert parsed(text) == [JsonNumber(one) for one in written]


@pytest.mark.parametrize(
    ("written", "plain"),
    [
        ("0", True),
        ("-0", True),
        ("-12", True),
        ("1.0", False),
        ("1e3", False),
        ("1E3", False),
        ("-1.5e-7", False),
    ],  # fmt: skip
)
def test_a_number_knows_whether_it_is_written_as_a_plain_integer(written: str, plain: bool) -> None:
    assert JsonNumber(written).is_plain_integer is plain


def test_a_number_of_a_million_digits_is_not_converted() -> None:
    (number,) = parsed("[" + "9" * 1_000_000 + "]", limit=2_000_000)  # type: ignore[misc]
    assert isinstance(number, JsonNumber)
    assert len(number.text) == 1_000_000


def test_strings_literals_and_objects_are_decoded() -> None:
    text = '{"s": "a\\"b\\\\c\\/d\\b\\f\\n\\r\\t\\u00e9\\u00C9", "t": true, "f": false, "n": null, "l": []}'
    assert parsed(text) == {"s": 'a"b\\c/d\b\f\n\r\t\u00e9\u00c9', "t": True, "f": False, "n": None, "l": []}


def test_surrogates_written_as_escapes_are_combined_in_pairs_and_kept_alone() -> None:
    assert parsed('["\\ud83d\\ude00", "\\ud800", "\\udc00\\ud800", "\\ud800x"]') == [
        "\U0001f600",
        "\ud800",
        "\udc00\ud800",
        "\ud800x",
    ]


def test_the_order_of_keys_is_kept() -> None:
    document = parsed('{"b": 1, "a": 2, "c": 3}')
    assert isinstance(document, dict)
    assert list(document) == ["b", "a", "c"]


# The standard library as a second opinion


def standard(text: str) -> tuple[bool, Any]:
    """What the standard library makes of the text: numbers as written, objects as lists of pairs, and NaN
    and Infinity refused."""

    def refuse(constant: str) -> object:
        raise ValueError(constant)

    try:
        value = json.loads(
            text, parse_int=JsonNumber, parse_float=JsonNumber, parse_constant=refuse, object_pairs_hook=list
        )
    except (ValueError, RecursionError):
        return False, None
    return True, value


def as_pairs(value: Any) -> Any:
    if isinstance(value, dict):
        return [(key, as_pairs(inner)) for key, inner in value.items()]
    if isinstance(value, list):
        return [as_pairs(inner) for inner in value]
    return value


def has_repeated_key(value: Any) -> bool:
    if isinstance(value, list) and all(isinstance(pair, tuple) for pair in value) and value:
        keys = [key for key, _ in value]
        return len(set(keys)) < len(keys) or any(has_repeated_key(inner) for _, inner in value)
    if isinstance(value, list):
        return any(has_repeated_key(inner) for inner in value)
    return False


def nesting(value: Any) -> int:
    if isinstance(value, list) and value and all(isinstance(pair, tuple) for pair in value):
        return 1 + max(nesting(inner) for _, inner in value)
    if isinstance(value, list):
        return 1 + max((nesting(inner) for inner in value), default=0)
    return 0


def assert_agrees_with_standard(text: str) -> None:
    accepted, expected = standard(text)
    try:
        value = parse_json(text.encode("utf-8"), NAME, 10**6)
    except InputError as error:
        if error.code is ErrorCode.ENCODING:
            assert text.startswith("\ufeff") and not accepted
        elif error.code is ErrorCode.DUPLICATE_KEY:
            assert accepted and has_repeated_key(expected)
        elif error.code is ErrorCode.DEPTH:
            assert not accepted or nesting(expected) > DEEPEST_NESTING
        else:
            assert error.code in (ErrorCode.JSON, ErrorCode.EMPTY)
            assert not accepted
        return
    assert accepted
    assert as_pairs(value) == expected
    assert nesting(expected) <= DEEPEST_NESTING


TOKENS = [
    "{", "}", "[", "]", ",", ":", " ", "\n", '"a"', '"b"', '"\\u00e9"', '"\\ud800"', '"x\\"y"', '"\\\\"',
    "0", "-0", "12", "1.5", "1e5", "-", ".", "e", "true", "false", "null", "NaN", "Infinity", '"', "\\",
    "tru", "\t", "01", '"\\uZZZZ"', "\x00", "\u00e9", "/", "\ufeff",
]  # fmt: skip


@REPRODUCIBLE
@given(st.lists(st.sampled_from(TOKENS), max_size=40))
def test_the_parser_agrees_with_the_standard_library_on_near_json_text(tokens: list[str]) -> None:
    assert_agrees_with_standard("".join(tokens))


JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False, allow_infinity=False) | st.text(),
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(st.text(max_size=5), inner, max_size=4),
    max_leaves=20,
)


@REPRODUCIBLE
@given(JSON_VALUES, st.booleans(), st.sampled_from([None, 0, 2, "\t"]))
def test_the_parser_agrees_with_the_standard_library_on_valid_json(
    value: object, ascii_only: bool, indent: int | str | None
) -> None:
    assert_agrees_with_standard(json.dumps(value, ensure_ascii=ascii_only, indent=indent))
