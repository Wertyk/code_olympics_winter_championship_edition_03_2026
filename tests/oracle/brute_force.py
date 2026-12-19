"""Reference answers for a race, found by visiting every integer scenario.

It tries each combination of clock corrections and, for each, every time of every event, and keeps what
satisfies every measurement written as the plain inequality of the model. It shares no reasoning with the
solver on purpose: when the two disagree, one of them is wrong.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

# Beyond this the enumeration runs for minutes; refusing is more useful than hanging.
_MAX_CORRECTION_COMBINATIONS = 200_000

Measurement = Mapping[str, Any]
Corrections = dict[str, int]


@dataclass(frozen=True)
class OracleAnswer:
    """What the enumeration saw.

    `outcomes` is collected from the scenarios, not computed from `lower` and `upper`, so that it can disagree
    with an answer that derives it from the bounds.
    """

    consistent: bool
    lower: int | None
    upper: int | None
    outcomes: frozenset[str]
    scenarios: int


def enumerate_race(race: Mapping[str, Any]) -> OracleAnswer:
    """Answer the query of a valid race; raise ValueError if there are too many corrections to try."""
    clocks: Sequence[Measurement] = race["clocks"]
    syncs: Sequence[Measurement] = race["sync"]
    _refuse_too_many_combinations(clocks)
    first, second = race["query"]
    observations_by_event = _observations_by_event(race["observations"])
    scenarios = 0
    gaps: set[int] = set()
    for corrections in _correction_combinations(clocks):
        if not _corrections_hold(corrections, clocks, syncs):
            continue
        times = {event: _event_times(found, corrections) for event, found in observations_by_event.items()}
        # Each observation names one event, so the times of different events are chosen independently.
        count = math.prod(len(values) for values in times.values())
        if count == 0:
            continue
        scenarios += count
        gaps.update(time_b - time_a for time_a in times[first] for time_b in times[second])
    if scenarios == 0:
        return OracleAnswer(consistent=False, lower=None, upper=None, outcomes=frozenset(), scenarios=0)
    return OracleAnswer(
        consistent=True,
        lower=min(gaps),
        upper=max(gaps),
        outcomes=frozenset(_outcome(gap) for gap in gaps),
        scenarios=scenarios,
    )


def _refuse_too_many_combinations(clocks: Sequence[Measurement]) -> None:
    combinations = math.prod(clock["correction"][1] - clock["correction"][0] + 1 for clock in clocks)
    if combinations > _MAX_CORRECTION_COMBINATIONS:
        raise ValueError(
            f"{combinations} combinations of clock corrections, more than {_MAX_CORRECTION_COMBINATIONS}"
        )


def _observations_by_event(observations: Sequence[Measurement]) -> dict[str, list[Measurement]]:
    by_event: dict[str, list[Measurement]] = {}
    for observation in observations:
        by_event.setdefault(observation["event"], []).append(observation)
    return by_event


def _correction_combinations(clocks: Sequence[Measurement]) -> Iterator[Corrections]:
    ids = [clock["id"] for clock in clocks]
    ranges = [range(clock["correction"][0], clock["correction"][1] + 1) for clock in clocks]
    for values in itertools.product(*ranges):
        yield dict(zip(ids, values))


def _corrections_hold(
    corrections: Corrections, clocks: Sequence[Measurement], syncs: Sequence[Measurement]
) -> bool:
    # The ranges above already respect the clocks; checking them again keeps every measurement an explicit
    # inequality that can be read against the model.
    return all(_clock_holds(clock, corrections) for clock in clocks) and all(
        _sync_holds(sync, corrections) for sync in syncs
    )


def _clock_holds(clock: Measurement, corrections: Corrections) -> bool:
    lo, hi = clock["correction"]
    return lo <= corrections[clock["id"]] <= hi


def _sync_holds(sync: Measurement, corrections: Corrections) -> bool:
    lo, hi = sync["range"]
    return lo <= corrections[sync["to"]] - corrections[sync["from"]] <= hi


def _observation_holds(observation: Measurement, time: int, corrections: Corrections) -> bool:
    reading, error = observation["reading"], observation["error"]
    return reading - error <= time - corrections[observation["clock"]] <= reading + error


def _event_times(observations: Sequence[Measurement], corrections: Corrections) -> list[int]:
    """Every time of one event that satisfies all of its observations."""
    # A time that satisfies every observation lies in the window of each one, so scanning any single window
    # misses nothing. The narrowest is the cheapest to scan.
    scanned = min(observations, key=lambda observation: observation["error"])
    centre = scanned["reading"] + corrections[scanned["clock"]]
    candidates = range(centre - scanned["error"], centre + scanned["error"] + 1)
    return [
        time
        for time in candidates
        if all(_observation_holds(observation, time, corrections) for observation in observations)
    ]


def _outcome(gap: int) -> str:
    if gap > 0:
        return "A"
    if gap < 0:
        return "B"
    return "TIE"
