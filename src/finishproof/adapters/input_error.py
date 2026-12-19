"""The input error of SPEC.md section 3.3, which every reader of a file raises and the command line prints.

The message has the form `error[CODE] LOCATION: explanation`. The location is one of three things: a file
name (or a command line option), a line and a column in the text, or a JSON path from the root `$`.
Text taken from the input reaches a terminal, so it is escaped to printable ASCII and cut to 40 characters.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Union

TEXT_LIMIT = 40
_CUT_MARK = "..."
# A key of this form cannot be mistaken for anything else after a dot; any other key is quoted.
_PLAIN_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

JsonPath = tuple[Union[str, int], ...]


class ErrorCode(Enum):
    """In the order of the table of section 3.3."""

    IO = "E_IO"
    TOO_LARGE = "E_TOO_LARGE"
    ENCODING = "E_ENCODING"
    EMPTY = "E_EMPTY"
    DEPTH = "E_DEPTH"
    JSON = "E_JSON"
    DUPLICATE_KEY = "E_DUPLICATE_KEY"
    FIELD = "E_FIELD"
    TYPE = "E_TYPE"
    NUMBER = "E_NUMBER"
    RANGE = "E_RANGE"
    VERSION = "E_VERSION"
    UNIT = "E_UNIT"
    ID = "E_ID"
    DUPLICATE_ID = "E_DUPLICATE_ID"
    LIMIT = "E_LIMIT"
    INTERVAL = "E_INTERVAL"
    REFERENCE = "E_REFERENCE"
    SYNC = "E_SYNC"
    QUERY = "E_QUERY"


@dataclass(frozen=True, slots=True)
class Position:
    """A place in the text: `line` counts line feeds, `column` counts characters; both start at 1."""

    line: int
    column: int


# A file name or an option, a place in the text, or a JSON path.
Location = Union[str, Position, JsonPath]


class InputError(ValueError):
    """The input cannot be used. The explanation is the program's own text and never quotes the input."""

    def __init__(self, code: ErrorCode, location: Location, explanation: str) -> None:
        super().__init__(code, location, explanation)
        self.code = code
        self.location = location
        self.explanation = explanation

    def __str__(self) -> str:
        return f"error[{self.code.value}] {shown_location(self.location)}: {self.explanation}"


def shown_location(location: Location) -> str:
    if isinstance(location, Position):
        return f"line {location.line}, column {location.column}"
    if isinstance(location, str):
        return "standard input" if location == "-" else escaped(location, keep_end=True)
    return "$" + "".join(_path_part(part) for part in location)


def _path_part(part: str | int) -> str:
    if isinstance(part, int):
        return f"[{part}]"
    if len(part) <= TEXT_LIMIT and _PLAIN_KEY.fullmatch(part):
        return "." + part
    return '["' + escaped(part) + '"]'


def escaped(text: str, *, keep_end: bool = False) -> str:
    """Keep up to TEXT_LIMIT printable ASCII characters, starting at the end for file names.

    Only as much of the text is escaped as can be shown, and an escape is never cut in half.
    """
    pieces: list[str] = []
    length = 0
    for char in reversed(text) if keep_end else text:
        piece = _escape(char)
        if length + len(piece) > TEXT_LIMIT:
            while length + len(_CUT_MARK) > TEXT_LIMIT:
                length -= len(pieces.pop())
            pieces.append(_CUT_MARK)
            break
        pieces.append(piece)
        length += len(piece)
    if keep_end:
        pieces.reverse()
    return "".join(pieces)


def _escape(char: str) -> str:
    # The backslash and the quote are escaped too, so that an escape in the message always means the program
    # wrote it, and a quoted key always ends at its closing quote.
    if char in '\\"':
        return "\\" + char
    point = ord(char)
    if 0x20 <= point < 0x7F:
        return char
    if point < 0x100:
        return f"\\x{point:02x}"
    if point < 0x10000:
        return f"\\u{point:04x}"
    return f"\\U{point:08x}"
