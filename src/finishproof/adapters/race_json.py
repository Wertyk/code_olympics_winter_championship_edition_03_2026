"""The race file of SPEC.md section 3: stages 3 and 4 of section 3.3 on the tree that strict_json reads.

Stage 3 checks every value, in the order of the fields in section 3 and never in the order of the file, so
that the same faults always give the same error. Only values that passed go into the model, whose constructor
checks the rules of a race as a whole (stage 4). The limits of section 3.1 belong to the file and are
checked here.
"""

from __future__ import annotations

import os
from typing import BinaryIO

from finishproof.adapters.input_error import ErrorCode, InputError, JsonPath
from finishproof.adapters.json_values import (
    check_version,
    fields,
    identifier,
    integer,
    json_list,
    json_object,
    string,
)
from finishproof.adapters.streams import FileName, read_source
from finishproof.adapters.strict_json import JsonValue, parse_json
from finishproof.domain.model import Clock, Interval, Observation, Query, Race, RaceRule, RaceRuleError, Sync

RACE_FILE_LIMIT = 65_536
LARGEST_RACE_NUMBER = 1_000_000_000_000
MOST_CLOCKS_AND_EVENTS = 64
MOST_MEASUREMENTS = 256
UNIT = "ms"

_FIELDS = ("version", "unit", "clocks", "observations", "sync", "query")
_CLOCK_FIELDS = ("id", "correction")
_OBSERVATION_FIELDS = ("id", "event", "clock", "reading", "error")
_SYNC_FIELDS = ("id", "from", "to", "range")

_CODES = {
    RaceRule.DUPLICATE_ID: ErrorCode.DUPLICATE_ID,
    RaceRule.INTERVAL: ErrorCode.INTERVAL,
    RaceRule.REFERENCE: ErrorCode.REFERENCE,
    RaceRule.SYNC: ErrorCode.SYNC,
    RaceRule.QUERY: ErrorCode.QUERY,
}


def read_race(name: FileName, stdin: BinaryIO | None = None) -> Race:
    """The race in the file, or in standard input when the name is "-"; InputError for the first fault."""
    race, _ = read_race_with_identity(name, stdin)
    return race


def read_race_with_identity(
    name: FileName, stdin: BinaryIO | None = None
) -> tuple[Race, os.stat_result | None]:
    data, identity = read_source(name, RACE_FILE_LIMIT, stdin)
    return race_from_bytes(data, name), identity


def race_from_bytes(data: bytes, name: FileName) -> Race:
    """The race in the content of the file `name`; InputError for the first fault of stages 1 to 4."""
    return race_from_document(parse_json(data, name, RACE_FILE_LIMIT))


def race_from_document(document: JsonValue) -> Race:
    """The race in a tree that passed stages 1 and 2, or InputError for the first fault of stages 3 and 4."""
    top = json_object(document, ())
    check_version(top, LARGEST_RACE_NUMBER)
    fields(top, (), _FIELDS)
    _check_unit(top["unit"])
    clocks = tuple(_clock(value, ("clocks", index)) for index, value in _items(top, "clocks"))
    observations = tuple(
        _observation(value, ("observations", index)) for index, value in _items(top, "observations")
    )
    syncs = tuple(_sync(value, ("sync", index)) for index, value in _items(top, "sync"))
    return _race(clocks, observations, syncs, _query(top["query"]))


# Stage 3


def _check_unit(value: JsonValue) -> None:
    if string(value, ("unit",)) != UNIT:
        raise InputError(ErrorCode.UNIT, ("unit",), f'the only supported unit is "{UNIT}"')


def _items(top: dict[str, JsonValue], name: str) -> enumerate[JsonValue]:
    return enumerate(json_list(top[name], (name,)))


def _clock(value: JsonValue, location: JsonPath) -> Clock:
    clock = fields(value, location, _CLOCK_FIELDS)
    return Clock(
        identifier(clock["id"], (*location, "id")),
        _interval(clock["correction"], (*location, "correction")),
    )


def _observation(value: JsonValue, location: JsonPath) -> Observation:
    observation = fields(value, location, _OBSERVATION_FIELDS)
    return Observation(
        id=identifier(observation["id"], (*location, "id")),
        event=identifier(observation["event"], (*location, "event")),
        clock=identifier(observation["clock"], (*location, "clock")),
        reading=_number(observation["reading"], (*location, "reading")),
        error=_number(observation["error"], (*location, "error")),
    )


def _sync(value: JsonValue, location: JsonPath) -> Sync:
    sync = fields(value, location, _SYNC_FIELDS)
    return Sync(
        id=identifier(sync["id"], (*location, "id")),
        source=identifier(sync["from"], (*location, "from")),
        target=identifier(sync["to"], (*location, "to")),
        range=_interval(sync["range"], (*location, "range")),
    )


def _interval(value: JsonValue, location: JsonPath) -> Interval:
    lo, hi = json_list(value, location, length=2)
    return Interval(_number(lo, (*location, 0)), _number(hi, (*location, 1)))


def _query(value: JsonValue) -> Query:
    first, second = json_list(value, ("query",), length=2)
    return Query(identifier(first, ("query", 0)), identifier(second, ("query", 1)))


def _number(value: JsonValue, location: JsonPath) -> int:
    return integer(value, location, LARGEST_RACE_NUMBER)


# Stage 4


def _race(
    clocks: tuple[Clock, ...], observations: tuple[Observation, ...], syncs: tuple[Sync, ...], query: Query
) -> Race:
    """The race, or the first broken rule in the order of the table of section 3.3. The model checks repeated
    identifiers first and every rule after them in the order of the table, so the limits, which come second
    there, are checked here between the two."""
    try:
        race = Race(clocks, observations, syncs, query)
    except RaceRuleError as error:
        broken = error
    else:
        _check_limits(clocks, observations, syncs)
        return race
    if broken.rule is not RaceRule.DUPLICATE_ID:
        _check_limits(clocks, observations, syncs)
    raise InputError(_CODES[broken.rule], broken.location, broken.explanation)


def _check_limits(
    clocks: tuple[Clock, ...], observations: tuple[Observation, ...], syncs: tuple[Sync, ...]
) -> None:
    """E_LIMIT at the first clock, event or measurement beyond a limit, counted in section 3 order."""
    clock_paths: list[JsonPath] = [("clocks", index) for index in range(len(clocks))]
    first_sightings: dict[str, JsonPath] = {}
    for index, observation in enumerate(observations):
        first_sightings.setdefault(observation.event, ("observations", index, "event"))
    _check_count(
        [*clock_paths, *first_sightings.values()],
        MOST_CLOCKS_AND_EVENTS,
        f"more than {MOST_CLOCKS_AND_EVENTS} clocks and distinct events together",
    )
    _check_count(
        [
            *clock_paths,
            *(("observations", index) for index in range(len(observations))),
            *(("sync", index) for index in range(len(syncs))),
        ],
        MOST_MEASUREMENTS,
        f"more than {MOST_MEASUREMENTS} clocks, observations and syncs together",
    )


def _check_count(counted: list[JsonPath], most: int, explanation: str) -> None:
    if len(counted) > most:
        raise InputError(ErrorCode.LIMIT, counted[most], explanation)
