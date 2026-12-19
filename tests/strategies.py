"""Small races in the shape of the race file of SPEC.md section 3.

The races are small enough for the oracle in tests/oracle/brute_force.py: one to three clocks, of which some
may observe nothing and some observe several events; the events A and B and sometimes an event F outside
the query; one or two observations of each event; and up to three syncs, some of them between the same two
clocks.

Measurements drawn independently of each other contradict in about half of the races, and the remaining
gaps are rarely bounded by exactly 0. So every race is drawn around a hidden scenario with event times close
together, and each measurement either holds in it or is moved off it on purpose. Clock intervals and sync
ranges stretch unequally to either side of that scenario, errors are 0 or 1, and a moved observation or sync
may contradict the others. With these choices each of the seven verdicts is common.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from hypothesis import strategies as st

from finishproof.domain.model import Clock, Interval, Observation, Query, Race, Sync

RaceFile = dict[str, Any]
RandInt = Callable[[int, int], int]

CLOCK_IDS = ("p", "q", "r")
OUTSIDE_EVENT = "F"


@st.composite
def race_files(draw: st.DrawFn, with_sync: bool = False) -> RaceFile:
    return draw_race(lambda lo, hi: draw(st.integers(lo, hi)), with_sync)


def draw_race(randint: RandInt, with_sync: bool = False) -> RaceFile:
    """Hypothesis can shrink each choice. Tests that count shares pass a seeded Random.randint instead,
    since Hypothesis also draws from the literals in the loaded modules.
    """

    def offset(most: int) -> int:
        return randint(-most, most) if randint(0, 1) else 0

    def around(value: int) -> list[int]:
        return [value - randint(0, 2), value + randint(0, 2)]

    names = ("A", "B", "F") if randint(0, 1) else CLOCK_IDS
    clock_ids = names[: randint(2 if with_sync else 1, 3)]
    corrections = {clock_id: randint(-2, 2) for clock_id in clock_ids}
    events = ["A", "B"] + ([OUTSIDE_EVENT] if randint(0, 1) else [])
    times = {event: randint(0, 2) for event in events}
    seen = [
        (event, clock_ids[randint(0, len(clock_ids) - 1)]) for event in events for _ in range(randint(1, 2))
    ]
    observations = []
    for index, (event, clock_id) in enumerate(seen):
        error = randint(0, 1)
        within = randint(-error, error)
        reading = times[event] - corrections[clock_id] + within + offset(1)
        observations.append(
            {"id": f"o{index}", "event": event, "clock": clock_id, "reading": reading, "error": error}
        )
    pairs = [(source, target) for source in clock_ids for target in clock_ids if source != target]
    least = 1 if with_sync else 0
    synced = [pairs[randint(0, len(pairs) - 1)] for _ in range(randint(least, 3))] if pairs else []
    syncs = [
        {
            "id": f"s{index}",
            "from": source,
            "to": target,
            "range": around(corrections[target] - corrections[source] + offset(3)),
        }
        for index, (source, target) in enumerate(synced)
    ]
    return {
        "version": 1,
        "unit": "ms",
        "clocks": [
            {"id": clock_id, "correction": around(corrections[clock_id])} for clock_id in clock_ids
        ],
        "observations": observations,
        "sync": syncs,
        "query": ["B", "A"] if randint(0, 1) else ["A", "B"],
    }


def race_from_file(race_file: RaceFile) -> Race:
    """The race that a race file of this shape describes. The real reader checks far more."""
    return Race(
        tuple(Clock(one["id"], Interval(*one["correction"])) for one in race_file["clocks"]),
        tuple(
            Observation(one["id"], one["event"], one["clock"], one["reading"], one["error"])
            for one in race_file["observations"]
        ),
        tuple(Sync(one["id"], one["from"], one["to"], Interval(*one["range"])) for one in race_file["sync"]),
        Query(*race_file["query"]),
    )
