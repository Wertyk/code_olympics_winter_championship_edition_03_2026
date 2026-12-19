"""The vocabulary of a race: clocks, observations, syncs, the query, scenarios, verdicts and steps.

A `Race` checks the rules of the race as a whole when it is created, so an invalid race cannot exist.
Sizes, the limit on numbers, the syntax of identifiers and JSON types belong to the reader of the race file:
races built for a threshold search have intervals wider than a file may contain.

Every type takes plain data only, checked by `require_exact`, and none is meant to be subclassed.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum
from types import MappingProxyType
from typing import final

Location = tuple[str | int, ...]

# No two corrections allowed in a race file can differ by more (sections 3.1 and 7).
LARGEST_K = 2_000_000_000_000


def require_exact(value: object, expected: type, what: str) -> None:
    """TypeError unless the type of the value is `expected` itself.

    A subclass can redefine comparison, hashing and arithmetic, so it is refused even where it would pass for
    its base: an int whose != always answers False, or a str whose hash changes between two look-ups, would
    let a false certificate through. bool is a subclass of int and is refused with it.
    """
    if type(value) is not expected:
        raise TypeError(f"{what} must be of type {expected.__name__}, not {type(value).__name__}")


@final
@dataclass(frozen=True, slots=True)
class Interval:
    """The closed interval from `lo` to `hi`."""

    lo: int
    hi: int

    def __post_init__(self) -> None:
        require_exact(self.lo, int, "the lower end of an interval")
        require_exact(self.hi, int, "the upper end of an interval")


@final
@dataclass(frozen=True, slots=True)
class Clock:
    id: str
    correction: Interval

    def __post_init__(self) -> None:
        require_exact(self.id, str, "the id of a clock")
        require_exact(self.correction, Interval, "the correction of a clock")


@final
@dataclass(frozen=True, slots=True)
class Observation:
    id: str
    event: str
    clock: str
    reading: int
    error: int

    def __post_init__(self) -> None:
        require_exact(self.id, str, "the id of an observation")
        require_exact(self.event, str, "the event of an observation")
        require_exact(self.clock, str, "the clock of an observation")
        require_exact(self.reading, int, "the reading of an observation")
        require_exact(self.error, int, "the error of an observation")


@final
@dataclass(frozen=True, slots=True)
class Sync:
    """`range` bounds C(target) - C(source); the race file calls the two clocks `from` and `to`."""

    id: str
    source: str
    target: str
    range: Interval

    def __post_init__(self) -> None:
        require_exact(self.id, str, "the id of a sync")
        require_exact(self.source, str, "the clock a sync is from")
        require_exact(self.target, str, "the clock a sync is to")
        require_exact(self.range, Interval, "the range of a sync")


@final
@dataclass(frozen=True, slots=True)
class Query:
    """The gap is T(second) - T(first): positive when the first event finished first."""

    first: str
    second: str

    def __post_init__(self) -> None:
        require_exact(self.first, str, "the first event of a query")
        require_exact(self.second, str, "the second event of a query")


@final
@dataclass(frozen=True, slots=True)
class Scenario:
    """Corrections by clock and event times by event."""

    corrections: Mapping[str, int]
    times: Mapping[str, int]

    def __post_init__(self) -> None:
        # Read-only copies: neither whoever receives the scenario nor whoever built it from a dictionary can
        # change it afterwards, so a finished report stays as it was checked.
        object.__setattr__(self, "corrections", _plain_values(self.corrections, "correction"))
        object.__setattr__(self, "times", _plain_values(self.times, "time"))


def _plain_values(named: Mapping[str, int], what: str) -> Mapping[str, int]:
    """A read-only copy, whose names and values are checked after copying: whatever the mapping that was
    passed in does, the copy holds exactly what was checked."""
    if not isinstance(named, Mapping):
        raise TypeError(f"the {what}s of a scenario must be a mapping, not {type(named).__name__}")
    copied = dict(named)
    for name, value in copied.items():
        require_exact(name, str, f"the name of a {what}")
        require_exact(value, int, f"a {what}")
    return MappingProxyType(copied)


class Verdict(Enum):
    A_PROVEN = "A_PROVEN"
    B_PROVEN = "B_PROVEN"
    TIE_PROVEN = "TIE_PROVEN"
    A_OR_TIE = "A_OR_TIE"
    B_OR_TIE = "B_OR_TIE"
    UNDECIDED = "UNDECIDED"
    INCONSISTENT = "INCONSISTENT"


class MeasurementKind(Enum):
    CLOCK = "clock"
    OBSERVATION = "observation"
    SYNC = "sync"


class Side(Enum):
    UPPER = "upper"
    LOWER = "lower"


@final
@dataclass(frozen=True, slots=True)
class Step:
    """One of the two inequalities of a measurement."""

    kind: MeasurementKind
    id: str
    side: Side

    def __post_init__(self) -> None:
        require_exact(self.kind, MeasurementKind, "the kind of a step")
        require_exact(self.id, str, "the id of a step")
        require_exact(self.side, Side, "the side of a step")


class RaceRule(Enum):
    DUPLICATE_ID = "DUPLICATE_ID"
    INTERVAL = "INTERVAL"
    REFERENCE = "REFERENCE"
    SYNC = "SYNC"
    QUERY = "QUERY"


class RaceRuleError(Exception):
    """A race breaks a rule. `location` uses the field names of the race file, such as ("clocks", 1, "id").

    The explanation never quotes the race, so whoever prints it decides how input text is escaped.
    """

    def __init__(self, rule: RaceRule, location: Location, explanation: str) -> None:
        super().__init__(explanation)
        self.rule = rule
        self.location = location
        self.explanation = explanation


class UnknownSyncError(Exception):
    def __init__(self, sync_id: str) -> None:
        super().__init__("the race has no sync with this identifier")
        self.sync_id = sync_id


@final
@dataclass(frozen=True, slots=True)
class Race:
    clocks: tuple[Clock, ...]
    observations: tuple[Observation, ...]
    syncs: tuple[Sync, ...]
    query: Query

    def __post_init__(self) -> None:
        # A list handed in could be changed after the check; a tuple cannot.
        object.__setattr__(self, "clocks", tuple(self.clocks))
        object.__setattr__(self, "observations", tuple(self.observations))
        object.__setattr__(self, "syncs", tuple(self.syncs))
        for clock in self.clocks:
            require_exact(clock, Clock, "a clock")
        for observation in self.observations:
            require_exact(observation, Observation, "an observation")
        for sync in self.syncs:
            require_exact(sync, Sync, "a sync")
        require_exact(self.query, Query, "the query")
        _check(self)

    @property
    def events(self) -> tuple[str, ...]:
        """Distinct event names in order of appearance: an event exists through its observations."""
        return tuple(dict.fromkeys(observation.event for observation in self.observations))

    def with_sync_limit(self, sync_id: str, k: int) -> Race:
        """The same race with the range of that sync replaced by [-k, k]."""
        require_exact(sync_id, str, "the id of a sync")
        require_exact(k, int, "the limit of a sync")
        for index, sync in enumerate(self.syncs):
            if sync.id == sync_id:
                limited = (replace(sync, range=Interval(-k, k)),)
                return replace(self, syncs=self.syncs[:index] + limited + self.syncs[index + 1 :])
        raise UnknownSyncError(sync_id)


# The rules are checked in the order of SPEC.md section 3.3, and each in the order of the race file, so that
# one race always gives the same error.


def _check(race: Race) -> None:
    for violation in (
        _duplicate_ids(race),
        _intervals(race),
        _references(race),
        _syncs_to_themselves(race),
        _query(race),
    ):
        first = next(violation, None)
        if first is not None:
            raise first


def _duplicate_ids(race: Race) -> Iterator[RaceRuleError]:
    lists: tuple[tuple[str, Sequence[Clock | Observation | Sync]], ...] = (
        ("clocks", race.clocks),
        ("observations", race.observations),
        ("sync", race.syncs),
    )
    for name, items in lists:
        seen: set[str] = set()
        for index, item in enumerate(items):
            if item.id in seen:
                yield RaceRuleError(
                    RaceRule.DUPLICATE_ID, (name, index, "id"), "identifier already used in this list"
                )
            seen.add(item.id)


def _intervals(race: Race) -> Iterator[RaceRuleError]:
    for index, clock in enumerate(race.clocks):
        if clock.correction.lo > clock.correction.hi:
            yield _empty_interval(("clocks", index, "correction"))
    for index, observation in enumerate(race.observations):
        if observation.error < 0:
            yield RaceRuleError(RaceRule.INTERVAL, ("observations", index, "error"), "error is negative")
    for index, sync in enumerate(race.syncs):
        if sync.range.lo > sync.range.hi:
            yield _empty_interval(("sync", index, "range"))


def _empty_interval(location: Location) -> RaceRuleError:
    return RaceRuleError(RaceRule.INTERVAL, location, "lower end is greater than upper end")


def _references(race: Race) -> Iterator[RaceRuleError]:
    clocks = {clock.id for clock in race.clocks}
    for index, observation in enumerate(race.observations):
        if observation.clock not in clocks:
            yield _unknown_clock(("observations", index, "clock"))
    for index, sync in enumerate(race.syncs):
        if sync.source not in clocks:
            yield _unknown_clock(("sync", index, "from"))
        if sync.target not in clocks:
            yield _unknown_clock(("sync", index, "to"))
    events = set(race.events)
    for index, event in enumerate((race.query.first, race.query.second)):
        if event not in events:
            yield RaceRuleError(RaceRule.REFERENCE, ("query", index), "no observation names this event")


def _unknown_clock(location: Location) -> RaceRuleError:
    return RaceRuleError(RaceRule.REFERENCE, location, "no clock has this identifier")


def _syncs_to_themselves(race: Race) -> Iterator[RaceRuleError]:
    for index, sync in enumerate(race.syncs):
        if sync.source == sync.target:
            yield RaceRuleError(RaceRule.SYNC, ("sync", index, "to"), "sync connects a clock to itself")


def _query(race: Race) -> Iterator[RaceRuleError]:
    if race.query.first == race.query.second:
        yield RaceRuleError(RaceRule.QUERY, ("query", 1), "query names the same event twice")
