"""Hypothesis strategies for small races in the shape of the race file of SPEC.md section 3.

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

from typing import Any

from hypothesis import strategies as st

from finishproof.domain.model import Clock, Interval, Observation, Query, Race, Sync

RaceFile = dict[str, Any]

CLOCK_IDS = ("p", "q", "r")
OUTSIDE_EVENT = "F"


def offsets(most: int) -> st.SearchStrategy[int]:
    """How far a measurement is moved off the hidden scenario: 0 about half of the time."""
    return st.one_of(st.just(0), st.integers(-most, most))


@st.composite
def around(draw: st.DrawFn, value: int, offset: int) -> list[int]:
    """[lo, hi] that reaches 0 to 2 below and above `value`, then moved by `offset`."""
    lo = value - draw(st.integers(0, 2))
    hi = value + draw(st.integers(0, 2))
    return [lo + offset, hi + offset]


@st.composite
def race_files(draw: st.DrawFn, with_sync: bool = False) -> RaceFile:
    """A small race file; with `with_sync`, one with at least two clocks and at least one sync."""
    clock_ids = CLOCK_IDS[: draw(st.integers(2 if with_sync else 1, 3))]
    corrections = {clock_id: draw(st.integers(-2, 2)) for clock_id in clock_ids}
    events = ["A", "B"] + ([OUTSIDE_EVENT] if draw(st.booleans()) else [])
    times = {event: draw(st.integers(0, 2)) for event in events}
    seen = [
        (event, draw(st.sampled_from(clock_ids))) for event in events for _ in range(draw(st.integers(1, 2)))
    ]
    observations = []
    for index, (event, clock_id) in enumerate(seen):
        error = draw(st.integers(0, 1))
        within = draw(st.integers(-error, error))
        reading = times[event] - corrections[clock_id] + within + draw(offsets(1))
        observations.append(
            {"id": f"o{index}", "event": event, "clock": clock_id, "reading": reading, "error": error}
        )
    pairs = [(source, target) for source in clock_ids for target in clock_ids if source != target]
    least = 1 if with_sync else 0
    synced = draw(st.lists(st.sampled_from(pairs), min_size=least, max_size=3)) if pairs else []
    syncs = [
        {
            "id": f"s{index}",
            "from": source,
            "to": target,
            "range": draw(around(corrections[target] - corrections[source], draw(offsets(3)))),
        }
        for index, (source, target) in enumerate(synced)
    ]
    return {
        "version": 1,
        "unit": "ms",
        "clocks": [
            {"id": clock_id, "correction": draw(around(corrections[clock_id], 0))} for clock_id in clock_ids
        ],
        "observations": observations,
        "sync": syncs,
        "query": draw(st.sampled_from([["A", "B"], ["B", "A"]])),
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
