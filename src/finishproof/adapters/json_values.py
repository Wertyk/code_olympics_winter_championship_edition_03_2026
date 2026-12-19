"""Stage 3 of SPEC.md section 3.3 for one value of a JSON tree: its type, its fields, its number, its word.

Every check raises InputError at the JSON path of the value. Race files and certificates share these checks
and differ only in the largest number they allow.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import TypeVar

from finishproof.adapters.input_error import ErrorCode, InputError, JsonPath
from finishproof.adapters.strict_json import JsonNumber, JsonValue
from finishproof.domain.model import Query

VERSION = 1
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")

_Word = TypeVar("_Word", bound=Enum)


def json_object(value: JsonValue, location: JsonPath) -> dict[str, JsonValue]:
    if not isinstance(value, dict):
        raise InputError(ErrorCode.TYPE, location, "expected an object")
    return value


def member(value: dict[str, JsonValue], name: str, location: JsonPath) -> JsonValue:
    if name not in value:
        raise InputError(ErrorCode.FIELD, (*location, name), "required field is missing")
    return value[name]


def fields(value: JsonValue, location: JsonPath, names: tuple[str, ...]) -> dict[str, JsonValue]:
    """The object, which must have exactly these fields. A missing one is reported before an unknown one,
    each in a fixed order, so that the order of the keys in the file does not change the error."""
    found = json_object(value, location)
    for name in names:
        member(found, name, location)
    for name in sorted(found):
        if name not in names:
            raise InputError(ErrorCode.FIELD, (*location, name), "unknown field")
    return found


def json_list(value: JsonValue, location: JsonPath, length: int | None = None) -> list[JsonValue]:
    if not isinstance(value, list):
        raise InputError(ErrorCode.TYPE, location, "expected a list")
    if length is not None and len(value) != length:
        raise InputError(ErrorCode.TYPE, location, f"expected a list of {length} values")
    return value


def string(value: JsonValue, location: JsonPath) -> str:
    if type(value) is not str:
        raise InputError(ErrorCode.TYPE, location, "expected a string")
    return value


def integer(value: JsonValue, location: JsonPath, largest: int) -> int:
    """A plain integer whose absolute value is at most `largest`. The digits are counted before the number is
    converted, so that a number of any length is refused at once."""
    if isinstance(value, JsonNumber):
        if not value.is_plain_integer:
            raise InputError(ErrorCode.NUMBER, location, "a fraction or an exponent is not a plain integer")
        # JSON forbids leading zeros, so a longer digit string cannot fit.
        if len(value.text.lstrip("-")) > len(str(largest)):
            raise InputError(ErrorCode.RANGE, location, f"the absolute value exceeds {largest}")
        number = int(value.text)
    elif type(value) is int:
        number = value
    else:
        raise InputError(ErrorCode.TYPE, location, "expected an integer")
    if abs(number) > largest:
        raise InputError(ErrorCode.RANGE, location, f"the absolute value exceeds {largest}")
    return number


def is_identifier(text: str) -> bool:
    return _IDENTIFIER.fullmatch(text) is not None


def identifier(value: JsonValue, location: JsonPath) -> str:
    text = string(value, location)
    if not is_identifier(text):
        raise InputError(
            ErrorCode.ID,
            location,
            "an identifier has 1 to 64 ASCII letters, digits, '_', '-' or '.', "
            "and starts with a letter or digit",
        )
    return text


def read_query(value: JsonValue) -> Query:
    first, second = json_list(value, ("query",), length=2)
    return Query(identifier(first, ("query", 0)), identifier(second, ("query", 1)))


def word(value: JsonValue, location: JsonPath, words: type[_Word]) -> _Word:
    text = string(value, location)
    for one in words:
        if one.value == text:
            return one
    allowed = ", ".join(str(one.value) for one in words)
    raise InputError(ErrorCode.TYPE, location, f"expected one of {allowed}")


def check_version(document: dict[str, JsonValue], largest: int) -> None:
    """Looked at before anything else in the document, so that a file of another version is reported as
    such and not by the first field that the other version may have changed."""
    location = ("version",)
    if integer(member(document, "version", ()), location, largest) != VERSION:
        raise InputError(ErrorCode.VERSION, location, f"the only supported version is {VERSION}")
