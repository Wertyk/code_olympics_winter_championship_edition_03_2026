"""Reference answers for a race, found by visiting every integer scenario.

It tries each combination of clock corrections and, for each, every time of every event, and keeps what
satisfies every measurement written as the plain inequality of the model. It shares no reasoning with the
solver on purpose: when the two disagree, one of them is wrong.

Before it builds anything it estimates its work and refuses a race that would take too long.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

# Refusing is more useful than hanging. A combination of corrections takes at least four steps, so this
# admits up to 200 000 combinations, and the slowest race within it takes under a second.
_MAX_STEPS = 800_000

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
    """Answer the query of a valid race; raise ValueError if it needs more than _MAX_STEPS steps."""
    steps = estimated_steps(race)
    if steps > _MAX_STEPS:
        raise ValueError(f"an estimated {steps} steps, more than {_MAX_STEPS}")
    clocks: Sequence[Measurement] = race["clocks"]
    syncs: Sequence[Measurement] = race["sync"]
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
    lower, upper = min(gaps), max(gaps)
    # Distinct integer gaps fill their interval exactly when none of its values is missing.
    assert len(gaps) == upper - lower + 1
    return OracleAnswer(
        consistent=True,
        lower=lower,
        upper=upper,
        outcomes=frozenset(_outcome(gap) for gap in gaps),
        scenarios=scenarios,
    )


def estimated_steps(race: Mapping[str, Any]) -> int:
    """An upper bound of the steps of enumerate_race, computed from the numbers in the race alone.

    For every combination of corrections: one step for each clock and each sync, one for each observation at
    each time of the window scanned for its event, and one for each pair of times of the two queried events.
    """
    combinations = math.prod(hi - lo + 1 for lo, hi in (clock["correction"] for clock in race["clocks"]))
    windows: dict[str, int] = {}
    counts: dict[str, int] = {}
    for observation in race["observations"]:
        event, window = observation["event"], 2 * observation["error"] + 1
        windows[event] = min(window, windows.get(event, window))
        counts[event] = counts.get(event, 0) + 1
    first, second = race["query"]
    scans = sum(window * counts[event] for event, window in windows.items())
    per_combination = len(race["clocks"]) + len(race["sync"]) + scans + windows[first] * windows[second]
    return combinations * per_combination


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
    # misses nothing. The narrowest is the cheapest to scan, and it is the one that estimated_steps counts.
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
