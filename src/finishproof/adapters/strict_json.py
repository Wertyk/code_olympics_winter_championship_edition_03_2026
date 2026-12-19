"""Bytes in, JSON tree out: stages 1 and 2 of SPEC.md section 3.3, for any JSON document.

Stage 1 checks, in this order, that the file can be read, is within its size limit, is UTF-8 without a byte
order mark, holds more than whitespace, is nested no deeper than 8 levels and is JSON as RFC 8259 defines it.
Stage 2 refuses a key that appears twice in one object. Only then is the tree handed out.

The standard decoder is not used: it accepts NaN and Infinity, keeps the last of two equal keys, converts
numbers before anyone can look at how they were written, and descends once for every level of nesting.
"""

from __future__ import annotations

import io
import os
import re
import sys
from dataclasses import dataclass
from typing import BinaryIO, Union

from finishproof.adapters.input_error import ErrorCode, InputError, JsonPath, Position

DEEPEST_NESTING = 8
STANDARD_INPUT = "-"

_BYTE_ORDER_MARK = b"\xef\xbb\xbf"
_JSON_WHITESPACE = " \t\n\r"
_WHITESPACE = re.compile(r"[ \t\n\r]*")
# RFC 8259 section 6, with ASCII digits only: \d would let other scripts' digits in.
_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?")
_STRING_RUN = re.compile(r'[^"\\\x00-\x1f]*')
_HEX4 = re.compile(r"[0-9a-fA-F]{4}")
_SIMPLE_ESCAPES = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
_LITERALS: tuple[tuple[str, bool | None], ...] = (("true", True), ("false", False), ("null", None))
_NOT_NUMBERS = ("NaN", "Infinity", "-Infinity")
# A string, even one without its closing quote, or a bracket. Everything else is skipped by the search.
_NESTING_TOKEN = re.compile(r'"[^"\\]*(?:\\.[^"\\]*)*"?|[\[\]{}]', re.DOTALL)


@dataclass(frozen=True, slots=True)
class JsonNumber:
    """A number exactly as written, so that a later stage can tell a fraction or an exponent from an integer
    that is too large, and need not convert a number of any length to find out."""

    text: str

    @property
    def is_plain_integer(self) -> bool:
        return not any(mark in self.text for mark in ".eE")


# Already decoded documents may have ints. The parser always retains the spelling as a JsonNumber.
JsonValue = Union[dict[str, "JsonValue"], list["JsonValue"], str, JsonNumber, int, bool, None]


# Reading

FileName = str | os.PathLike[str]


def read_input(name: FileName, limit: int, stdin: BinaryIO | None = None) -> bytes:
    """At most limit + 1 bytes of the file, or of standard input when the name is "-". E_IO if it cannot be
    read; the size itself is judged by parse_json."""
    name = os.fspath(name)
    try:
        if name == STANDARD_INPUT:
            stream = stdin if stdin is not None else getattr(sys.stdin, "buffer", None)
            if stream is None:
                raise OSError("standard input is not available")
            return _read_stream(stream, limit)
        with open(name, "rb", buffering=0, opener=_open_nonblocking) as source:
            # Opening must not wait for a missing writer. Reads must wait between writes.
            if hasattr(os, "O_NONBLOCK"):
                os.set_blocking(source.fileno(), True)
            return _read_stream(source, limit)
    except (OSError, ValueError) as error:
        raise InputError(ErrorCode.IO, name, _why_not_opened(error)) from None


def _open_nonblocking(name: str, flags: int) -> int:
    return os.open(name, flags | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0))


def _read_stream(stream: BinaryIO, limit: int) -> bytes:
    # BufferedReader.read may fetch another whole buffer just to get the last byte.
    read = stream.read1 if isinstance(stream, io.BufferedReader) else stream.read
    data = bytearray()
    while len(data) <= limit:
        chunk = read(limit + 1 - len(data))
        if chunk is None:
            raise BlockingIOError
        if not chunk:
            break
        data.extend(chunk)
    return bytes(data)


def _why_not_opened(error: Exception) -> str:
    # Messages of the system may be translated and are not ASCII everywhere, so they are not passed on.
    if isinstance(error, FileNotFoundError):
        return "no such file"
    if isinstance(error, IsADirectoryError):
        return "is a directory"
    if isinstance(error, PermissionError):
        return "permission denied"
    return "cannot be read"


# Stages 1 and 2


def parse_json(data: bytes, name: FileName, limit: int) -> JsonValue:
    """The JSON tree in the data; InputError for the first fault of stages 1 and 2.

    Objects are dictionaries in the order of their keys, numbers are JsonNumber, and strings may hold lone
    surrogates, which JSON allows as escapes.
    """
    text = _text(data, os.fspath(name), limit)
    _check_nesting(text)
    parser = _Parser(text)
    document = parser.document()
    if parser.repeated_key is not None:
        raise InputError(ErrorCode.DUPLICATE_KEY, parser.repeated_key, "key appears twice in one object")
    return document


def _text(data: bytes, name: str, limit: int) -> str:
    if len(data) > limit:
        raise InputError(ErrorCode.TOO_LARGE, name, f"the file is larger than {limit} bytes")
    if data.startswith(_BYTE_ORDER_MARK):
        raise InputError(ErrorCode.ENCODING, name, "the file starts with a byte order mark")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise InputError(ErrorCode.ENCODING, name, f"invalid UTF-8 at byte {error.start}") from None
    if not text.strip(_JSON_WHITESPACE):
        raise InputError(ErrorCode.EMPTY, name, "the file holds nothing but whitespace")
    return text


def _check_nesting(text: str) -> None:
    """E_DEPTH at the first bracket that opens a level beyond the limit, counting only brackets outside
    strings. It runs before the parser, so the parser never descends further than the limit."""
    depth = 0
    for token in _NESTING_TOKEN.finditer(text):
        bracket = token.group()
        if bracket in "[{":
            depth += 1
            if depth > DEEPEST_NESTING:
                explanation = f"nested deeper than {DEEPEST_NESTING} levels"
                raise InputError(ErrorCode.DEPTH, position(text, token.start()), explanation)
        elif bracket in "]}":
            # A closing bracket that closes nothing is a JSON error, which the parser reports.
            depth = max(depth - 1, 0)


def position(text: str, offset: int) -> Position:
    line_start = text.rfind("\n", 0, offset) + 1
    return Position(text.count("\n", 0, offset) + 1, offset - line_start + 1)


class _Parser:
    """Recursive descent over the text. The first repeated key in the order of the text is remembered, and
    reported only if the whole text is JSON, because stage 1 comes first."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.offset = 0
        self.repeated_key: JsonPath | None = None

    def document(self) -> JsonValue:
        self._skip_whitespace()
        value = self._value(())
        self._skip_whitespace()
        if self.offset < len(self.text):
            raise self._error("text after the end of the JSON document")
        return value

    def _error(self, explanation: str, offset: int | None = None) -> InputError:
        where = self.offset if offset is None else offset
        return InputError(ErrorCode.JSON, position(self.text, where), explanation)

    def _skip_whitespace(self) -> None:
        match = _WHITESPACE.match(self.text, self.offset)
        assert match is not None  # the pattern matches the empty string
        self.offset = match.end()

    def _next(self) -> str:
        return self.text[self.offset : self.offset + 1]

    def _value(self, path: JsonPath) -> JsonValue:
        char = self._next()
        if char == "{":
            return self._object(path)
        if char == "[":
            return self._array(path)
        if char == '"':
            return self._string()
        for word in _NOT_NUMBERS:
            if self.text.startswith(word, self.offset):
                raise self._error("NaN and Infinity are not numbers in JSON")
        if char == "-" or "0" <= char <= "9":
            return self._number()
        for word, value in _LITERALS:
            if self.text.startswith(word, self.offset):
                self.offset += len(word)
                return value
        raise self._error("expected a value")

    def _object(self, path: JsonPath) -> dict[str, JsonValue]:
        members: dict[str, JsonValue] = {}
        self.offset += 1
        self._skip_whitespace()
        if self._next() == "}":
            self.offset += 1
            return members
        while True:
            if self._next() != '"':
                raise self._error("expected a key in double quotes")
            key = self._string()
            self._skip_whitespace()
            if self._next() != ":":
                raise self._error("expected ':' after the key")
            self.offset += 1
            self._skip_whitespace()
            if key in members and self.repeated_key is None:
                self.repeated_key = (*path, key)
            value = self._value((*path, key))
            members.setdefault(key, value)
            self._skip_whitespace()
            char = self._next()
            self.offset += 1
            if char == "}":
                return members
            if char != ",":
                raise self._error("expected ',' or '}'", self.offset - 1)
            self._skip_whitespace()

    def _array(self, path: JsonPath) -> list[JsonValue]:
        items: list[JsonValue] = []
        self.offset += 1
        self._skip_whitespace()
        if self._next() == "]":
            self.offset += 1
            return items
        while True:
            items.append(self._value((*path, len(items))))
            self._skip_whitespace()
            char = self._next()
            self.offset += 1
            if char == "]":
                return items
            if char != ",":
                raise self._error("expected ',' or ']'", self.offset - 1)
            self._skip_whitespace()

    def _number(self) -> JsonNumber:
        match = _NUMBER.match(self.text, self.offset)
        if match is None:
            raise self._error("expected a value")
        self.offset = match.end()
        return JsonNumber(match.group())

    def _string(self) -> str:
        opening = self.offset
        text = self.text
        offset = opening + 1
        pieces: list[str] = []
        while True:
            run = _STRING_RUN.match(text, offset)
            assert run is not None  # the pattern matches the empty string
            pieces.append(run.group())
            offset = run.end()
            char = text[offset : offset + 1]
            if char == '"':
                self.offset = offset + 1
                return "".join(pieces)
            if char == "\\":
                piece, offset = self._escape(offset)
                pieces.append(piece)
            elif char:
                raise self._error("control character in a string; it must be written as an escape", offset)
            else:
                raise self._error("string without its closing quote", opening)

    def _escape(self, backslash: int) -> tuple[str, int]:
        """The character that the escape at this offset stands for, and the offset after the escape."""
        code = self.text[backslash + 1 : backslash + 2]
        if code in _SIMPLE_ESCAPES:
            return _SIMPLE_ESCAPES[code], backslash + 2
        unit = self._unicode_unit(backslash) if code == "u" else None
        if unit is None:
            raise self._error("invalid escape in a string", backslash)
        end = backslash + 6
        # JSON writes a character beyond U+FFFF as two escapes, a high and a low surrogate.
        low = self._unicode_unit(end) if 0xD800 <= unit < 0xDC00 else None
        if low is not None and 0xDC00 <= low < 0xE000:
            return chr(0x10000 + ((unit - 0xD800) << 10) + (low - 0xDC00)), end + 6
        return chr(unit), end

    def _unicode_unit(self, backslash: int) -> int | None:
        if not self.text.startswith("\\u", backslash):
            return None
        digits = _HEX4.match(self.text, backslash + 2)
        return None if digits is None else int(digits.group(), 16)
