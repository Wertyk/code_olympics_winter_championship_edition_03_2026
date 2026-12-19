"""The solver and the oracle give the same answers for small races.

The two share no reasoning: the oracle visits every integer scenario, the solver follows shortest paths. A
contradiction is the absence of a scenario, the bounds are the extreme gaps of the scenarios, and a tie is
possible when some scenario has gap 0 (SPEC.md sections 2 and 5.2).
"""

from __future__ import annotations

from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st

from finishproof.domain.model import Clock, Interval, Observation, Query, Race, Sync
from finishproof.domain.solver import Conflict, Solution, solve

from .brute_force import enumerate_race

# Same cases on every run, and no example database left behind.
REPRODUCIBLE = settings(derandomize=True, database=None, deadline=None, max_examples=500)


def as_race(race_file: dict[str, Any]) -> Race:
    return Race(
        tuple(Clock(one["id"], Interval(*one["correction"])) for one in race_file["clocks"]),
        tuple(
            Observation(one["id"], one["event"], one["clock"], one["reading"], one["error"])
            for one in race_file["observations"]
        ),
        tuple(Sync(one["id"], one["from"], one["to"], Interval(*one["range"])) for one in race_file["sync"]),
        Query(*race_file["query"]),
    )


@st.composite
def intervals(draw: st.DrawFn) -> list[int]:
    lo = draw(st.integers(-5, 5))
    return [lo, lo + draw(st.integers(0, 4))]


@st.composite
def race_files(draw: st.DrawFn) -> dict[str, Any]:
    """Up to three clocks, some observing nothing, events outside the query and up to three syncs."""
    names = draw(st.sampled_from([["p", "q", "r"], ["A", "B", "F"]]))
    clock_ids = names[: draw(st.integers(1, 3))]
    events = ["A", "B", *draw(st.lists(st.sampled_from(["A", "B", "F"]), max_size=3))]
    observations = [
        {
            "id": f"o{index}",
            "event": event,
            "clock": draw(st.sampled_from(clock_ids)),
            "reading": draw(st.integers(-5, 5)),
            "error": draw(st.integers(0, 2)),
        }
        for index, event in enumerate(events)
    ]
    pairs = [(source, target) for source in clock_ids for target in clock_ids if source != target]
    chosen = draw(st.lists(st.sampled_from(pairs), max_size=3)) if pairs else []
    return {
        "version": 1,
        "unit": "ms",
        "clocks": [{"id": clock_id, "correction": draw(intervals())} for clock_id in clock_ids],
        "observations": observations,
        "sync": [
            {"id": f"s{index}", "from": source, "to": target, "range": draw(intervals())}
            for index, (source, target) in enumerate(chosen)
        ],
        "query": draw(st.sampled_from([["A", "B"], ["B", "A"]])),
    }


@REPRODUCIBLE
@given(race_files())
def test_solver_and_oracle_agree_on_contradiction_bounds_and_tie(race_file: dict[str, Any]) -> None:
    answer = enumerate_race(race_file)
    result = solve(as_race(race_file))
    if not answer.consistent:
        assert isinstance(result, Conflict)
        return
    assert isinstance(result, Solution)
    assert (result.lower, result.upper) == (answer.lower, answer.upper)
    assert (result.tie_scenario is not None) is ("TIE" in answer.outcomes)
