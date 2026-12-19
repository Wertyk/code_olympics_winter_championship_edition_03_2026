"""Exact bounds of the gap, the scenarios that reach them, and conflicts.

Expected gaps come from SPEC.md section 6. Chains are followed with the tables of section 5.1 and scenarios
are checked with the inequalities of section 2, both written out below, so that no check relies on the
constraint graph that the solver uses.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from finishproof.domain.model import MeasurementKind, Query, Race, Scenario, Side, Step
from finishproof.domain.solver import Conflict, Solution, solve

from .races import LIMIT, LIMIT_CLOCKS, clock, limit_race, observation, photo_finish, race, sync

CLOCK, OBSERVATION, SYNC = MeasurementKind.CLOCK, MeasurementKind.OBSERVATION, MeasurementKind.SYNC
UPPER, LOWER = Side.UPPER, Side.LOWER
ROOT = Path(__file__).resolve().parents[2]

# Same cases on every run, and no example database left behind.
REPRODUCIBLE = settings(derandomize=True, database=None, deadline=None, max_examples=400)


# Steps and chains, from the tables of SPEC.md section 5.1.
# A node is ("ZERO", ""), ("C", clock) or ("T", event).

Node = tuple[str, str]
ZERO: Node = ("ZERO", "")


def C(clock_id: str) -> Node:
    return ("C", clock_id)


def T(event: str) -> Node:
    return ("T", event)


def measurement(race_: Race, kind: MeasurementKind, id_: str) -> tuple[Node, Node, int, int]:
    """x, y, lo and hi of the measurement lo <= y - x <= hi."""
    if kind is CLOCK:
        (measured,) = [one for one in race_.clocks if one.id == id_]
        return ZERO, C(measured.id), measured.correction.lo, measured.correction.hi
    if kind is OBSERVATION:
        (seen,) = [one for one in race_.observations if one.id == id_]
        return C(seen.clock), T(seen.event), seen.reading - seen.error, seen.reading + seen.error
    (synced,) = [one for one in race_.syncs if one.id == id_]
    return C(synced.source), C(synced.target), synced.range.lo, synced.range.hi


def inequality(race_: Race, step: Step) -> tuple[Node, Node, int]:
    """Where a step goes from, where it goes to, and its weight."""
    x, y, lo, hi = measurement(race_, step.kind, step.id)
    return (x, y, hi) if step.side is UPPER else (y, x, -lo)


def weights(race_: Race, chain: Sequence[Step]) -> list[int]:
    return [inequality(race_, step)[2] for step in chain]


def walk(race_: Race, chain: Sequence[Step]) -> tuple[list[Node], int]:
    """The nodes that a chain visits and its total weight. Each step starts where the previous one ended."""
    assert len(chain) > 0, "a chain is never empty"
    nodes = [inequality(race_, chain[0])[0]]
    total = 0
    for step in chain:
        start, end, weight = inequality(race_, step)
        assert start == nodes[-1], f"{step} does not start where the previous step ended"
        nodes.append(end)
        total += weight
    return nodes, total


def assert_proves(race_: Race, chain: Sequence[Step], start: Node, end: Node, weight: int) -> None:
    """The chain is a path from start to end that visits no node twice and proves end - start <= weight."""
    nodes, total = walk(race_, chain)
    assert (nodes[0], nodes[-1]) == (start, end)
    assert len(set(nodes)) == len(nodes), "a chain visits no node twice"
    assert total == weight


def conflict_weight(race_: Race, conflict: Conflict) -> int:
    """Check that the conflict is a closed path of negative weight that passes no node twice; return it."""
    nodes, total = walk(race_, conflict.chain)
    assert nodes[0] == nodes[-1], "a conflict ends where it starts"
    assert len(set(nodes[1:])) == len(nodes) - 1, "a conflict visits no other node twice"
    assert total < 0
    return total


# Scenarios, from the inequalities of SPEC.md section 2.


def broken_measurements(race_: Race, scenario: Scenario) -> list[str]:
    corrections, times = scenario.corrections, scenario.times
    broken = [
        measured.id
        for measured in race_.clocks
        if not measured.correction.lo <= corrections[measured.id] <= measured.correction.hi
    ]
    broken += [
        seen.id
        for seen in race_.observations
        if not seen.reading - seen.error
        <= times[seen.event] - corrections[seen.clock]
        <= seen.reading + seen.error
    ]
    broken += [
        synced.id
        for synced in race_.syncs
        if not synced.range.lo <= corrections[synced.target] - corrections[synced.source] <= synced.range.hi
    ]
    return broken


def gap_of(race_: Race, scenario: Scenario) -> int:
    return scenario.times[race_.query.second] - scenario.times[race_.query.first]


def assert_reaches(race_: Race, scenario: Scenario, gap: int) -> None:
    """The scenario names every clock and every event and nothing else, holds, and has this gap."""
    assert set(scenario.corrections) == {measured.id for measured in race_.clocks}
    assert set(scenario.times) == {seen.event for seen in race_.observations}
    values = [*scenario.corrections.values(), *scenario.times.values()]
    assert all(type(value) is int for value in values)
    assert broken_measurements(race_, scenario) == []
    assert gap_of(race_, scenario) == gap


def assert_proven(race_: Race, solution: Solution) -> None:
    """What SPEC.md section 5.2 promises about the bounds, the chains and the scenarios."""
    assert type(solution.lower) is int and type(solution.upper) is int
    assert solution.lower <= solution.upper
    first, second = T(race_.query.first), T(race_.query.second)
    assert_proves(race_, solution.upper_chain, first, second, solution.upper)
    assert_proves(race_, solution.lower_chain, second, first, -solution.lower)
    assert_reaches(race_, solution.upper_scenario, solution.upper)
    assert_reaches(race_, solution.lower_scenario, solution.lower)
    if solution.lower <= 0 <= solution.upper:
        assert solution.tie_scenario is not None
        assert_reaches(race_, solution.tie_scenario, 0)
    else:
        assert solution.tie_scenario is None


def solved(race_: Race) -> Solution:
    result = solve(race_)
    assert isinstance(result, Solution)
    assert_proven(race_, result)
    return result


def conflict_of(race_: Race) -> Conflict:
    result = solve(race_)
    assert isinstance(result, Conflict)
    return result


def bounds(race_: Race) -> tuple[int, int]:
    solution = solved(race_)
    return solution.lower, solution.upper


def swapped(race_: Race) -> Race:
    return replace(race_, query=Query(race_.query.second, race_.query.first))


# 6.1

PHOTO_FINISH_GAPS = [(4, (-1, 11)), (3, (0, 10)), (2, (1, 9)), (1, (2, 8)), (0, (3, 7))]


@pytest.mark.parametrize(("k", "gap"), PHOTO_FINISH_GAPS)
def test_photo_finish_gap_follows_the_sync_range(k: int, gap: tuple[int, int]) -> None:
    assert bounds(photo_finish(-k, k)) == gap


@pytest.mark.parametrize(("k", "gap"), PHOTO_FINISH_GAPS)
def test_swapped_query_turns_the_gap_into_minus_upper_to_minus_lower(k: int, gap: tuple[int, int]) -> None:
    lower, upper = gap
    assert bounds(swapped(photo_finish(-k, k))) == (-upper, -lower)


def test_swapped_query_of_section_6_1_gives_the_listed_gaps_for_k_3_and_2() -> None:
    assert bounds(swapped(photo_finish(-3, 3))) == (-10, 0)
    assert bounds(swapped(photo_finish(-2, 2))) == (-9, -1)


def test_chains_for_k_2_are_the_ones_listed_in_section_6_1() -> None:
    # T(A) and T(B) each touch only their own observation, and between the corrections s1 allows a difference
    # of 2 while the way through ZERO allows 2 + 2, so each of these chains is the only shortest one.
    race_ = photo_finish(-2, 2)
    solution = solved(race_)
    assert solution.lower_chain == (
        Step(OBSERVATION, "o2", LOWER),
        Step(SYNC, "s1", LOWER),
        Step(OBSERVATION, "o1", UPPER),
    )
    assert weights(race_, solution.lower_chain) == [-10004, 2, 10001]
    assert sum(weights(race_, solution.lower_chain)) == -1
    assert solution.upper_chain == (
        Step(OBSERVATION, "o1", LOWER),
        Step(SYNC, "s1", UPPER),
        Step(OBSERVATION, "o2", UPPER),
    )
    assert weights(race_, solution.upper_chain) == [-9999, 2, 10006]
    assert sum(weights(race_, solution.upper_chain)) == 9


def test_with_two_shortest_lower_chains_for_k_4_either_one_proves_the_bound() -> None:
    # Between the corrections, s1 and the way through ZERO both allow 4.
    race_ = photo_finish(-4, 4)
    solution = solved(race_)
    assert solution.lower == -1
    assert len(solution.lower_chain) in (3, 4)


# 6.2


def one_clock(correction: int = 50) -> Race:
    return race(
        [clock("c", -correction, correction)],
        [observation("o1", "A", "c", 10000, 1), observation("o2", "B", "c", 10005, 1)],
    )


def test_a_correction_shared_by_one_clock_cancels_out_of_the_gap() -> None:
    solution = solved(one_clock())
    assert (solution.lower, solution.upper) == (3, 7)
    used = {step.kind for step in solution.lower_chain + solution.upper_chain}
    assert used == {OBSERVATION}


# 6.3


def test_equal_readings_without_error_on_one_clock_prove_a_tie() -> None:
    exact_tie = race(
        [clock("c", -5, 5)], [observation("o1", "A", "c", 10000, 0), observation("o2", "B", "c", 10000, 0)]
    )
    solution = solved(exact_tie)
    assert (solution.lower, solution.upper) == (0, 0)
    assert solution.tie_scenario is not None


# 6.4


@pytest.mark.parametrize(("flash_on_right", "gap"), [(5003, (0, 4)), (5002, (1, 5))])
def test_a_shared_flash_outside_the_query_restricts_the_clocks(
    flash_on_right: int, gap: tuple[int, int]
) -> None:
    shared_flash = race(
        [clock("left", -50, 50), clock("right", -50, 50)],
        [
            observation("o1", "A", "left", 10000, 1),
            observation("o2", "B", "right", 10005, 1),
            observation("f1", "F", "left", 5000, 0),
            observation("f2", "F", "right", flash_on_right, 0),
        ],
    )
    assert bounds(shared_flash) == gap


# 6.6


@pytest.mark.parametrize(
    ("readings_of_a", "gap"), [((10000,), (1, 5)), ((10001,), (0, 4)), ((10000, 10001), (1, 4))]
)
def test_all_observations_of_one_event_hold_at_once(
    readings_of_a: tuple[int, ...], gap: tuple[int, int]
) -> None:
    observations_of_a = [
        observation(f"a{number}", "A", "c", reading, 1) for number, reading in enumerate(readings_of_a)
    ]
    two_readings = race([clock("c", -3, 3)], [*observations_of_a, observation("b", "B", "c", 10003, 1)])
    assert bounds(two_readings) == gap


# The tie scenario, around zero.


@pytest.mark.parametrize(
    ("lower", "upper", "tie"),
    [(-1, -1, False), (-1, 0, True), (-1, 1, True), (0, 0, True), (0, 1, True), (1, 1, False)],
)
def test_a_tie_scenario_exists_exactly_when_lower_is_at_most_0_and_upper_at_least_0(
    lower: int, upper: int, tie: bool
) -> None:
    # T(A) = 0 + C(fixed) = 0 and T(B) = 0 + C(free), so the gap is C(free), anywhere in [lower, upper].
    around_zero = race(
        [clock("fixed", 0, 0), clock("free", lower, upper)],
        [observation("a", "A", "fixed", 0, 0), observation("b", "B", "free", 0, 0)],
    )
    solution = solved(around_zero)
    assert (solution.lower, solution.upper) == (lower, upper)
    assert (solution.tie_scenario is not None) is tie


# Conflicts


def test_the_contradiction_of_section_6_5_is_a_closed_chain_of_weight_minus_6() -> None:
    race_ = photo_finish(10, 12)
    conflict = conflict_of(race_)
    assert conflict_weight(race_, conflict) == -6
    # Every other closed path of this race weighs at least 0, so the chain is the one of section 6.5.
    assert Counter(conflict.chain) == Counter(
        [Step(CLOCK, "right", UPPER), Step(SYNC, "s1", LOWER), Step(CLOCK, "left", LOWER)]
    )


def test_a_conflict_inside_the_syncs_alone_uses_only_syncs() -> None:
    # Each sync claims 5, so the three differences around the triangle add up to 15 instead of 0.
    triangle = race(
        [clock("a", -100, 100), clock("b", -100, 100), clock("c", -100, 100)],
        [observation("oa", "A", "a", 10, 0), observation("ob", "B", "b", 10, 0)],
        [sync("s1", "a", "b", 5, 5), sync("s2", "b", "c", 5, 5), sync("s3", "c", "a", 5, 5)],
    )
    conflict = conflict_of(triangle)
    # A closed path through ZERO weighs at least 100 + 100 - 5 - 5.
    assert conflict_weight(triangle, conflict) == -15
    assert Counter(conflict.chain) == Counter(
        [Step(SYNC, "s1", LOWER), Step(SYNC, "s2", LOWER), Step(SYNC, "s3", LOWER)]
    )


def test_two_observations_of_one_event_by_one_clock_that_disagree_are_a_conflict() -> None:
    # T(A) - C(c) lies in [99, 101] by o1 and in [109, 111] by o2.
    disagreeing = race(
        [clock("c", -5, 5)],
        [
            observation("o1", "A", "c", 100, 1),
            observation("o2", "A", "c", 110, 1),
            observation("o3", "B", "c", 200, 1),
        ],
    )
    conflict = conflict_of(disagreeing)
    assert conflict_weight(disagreeing, conflict) == -8
    expected = [Step(OBSERVATION, "o1", UPPER), Step(OBSERVATION, "o2", LOWER)]
    assert Counter(conflict.chain) == Counter(expected)


def test_a_conflict_that_does_not_touch_the_events_of_the_query_is_found() -> None:
    # Clocks x and y are exact and agree, but saw one flash 5 ms apart. A and B are consistent on their own.
    race_ = photo_finish(-4, 4)
    elsewhere = race(
        [*race_.clocks, clock("x", 0, 0), clock("y", 0, 0)],
        [*race_.observations, observation("f1", "F", "x", 100, 0), observation("f2", "F", "y", 105, 0)],
        race_.syncs,
    )
    conflict = conflict_of(elsewhere)
    assert conflict_weight(elsewhere, conflict) == -5
    nodes, _ = walk(elsewhere, conflict.chain)
    assert not {T("A"), T("B")} & set(nodes)


@pytest.mark.parametrize(
    ("sync_range", "contradicts"),
    [
        pytest.param((5, 5), True, id="by 1 ms"),
        pytest.param((4, 4), False, id="by 0 ms"),
    ],
)
def test_corrections_within_2_of_zero_contradict_a_sync_of_5_but_not_one_of_4(
    sync_range: tuple[int, int], contradicts: bool
) -> None:
    race_ = photo_finish(*sync_range)
    if contradicts:
        assert conflict_weight(race_, conflict_of(race_)) == -1
    else:
        # Section 6.1: gap = 5 + 4 + (error of o2 - error of o1).
        assert bounds(race_) == (7, 11)


@pytest.mark.parametrize(
    ("reading", "contradicts"),
    [
        pytest.param(103, True, id="by 1 ms"),
        pytest.param(102, False, id="by 0 ms"),
    ],
)
def test_two_observations_of_one_event_that_miss_each_other_by_1_contradict(
    reading: int, contradicts: bool
) -> None:
    # T(A) - C(c) lies in [99, 101] by o1 and in [reading - 1, reading + 1] by o2.
    race_ = race(
        [clock("c", -5, 5)],
        [
            observation("o1", "A", "c", 100, 1),
            observation("o2", "A", "c", reading, 1),
            observation("o3", "B", "c", 200, 1),
        ],
    )
    if contradicts:
        assert conflict_weight(race_, conflict_of(race_)) == -1
    else:
        # T(A) - C(c) = 101 and T(B) - C(c) in [199, 201].
        assert bounds(race_) == (98, 100)


# The limits of SPEC.md section 3.1


def numbers_of(race_: Race) -> list[int]:
    return [
        *(value for one in race_.clocks for value in (one.correction.lo, one.correction.hi)),
        *(value for one in race_.observations for value in (one.reading, one.error)),
        *(value for one in race_.syncs for value in (one.range.lo, one.range.hi)),
    ]


@pytest.mark.parametrize("contradiction", [False, True], ids=["consistent", "contradictory"])
def test_the_race_built_for_the_limits_is_at_the_limits(contradiction: bool) -> None:
    race_ = limit_race(contradiction)
    assert len(race_.clocks) + len({seen.event for seen in race_.observations}) == 64
    assert len(race_.clocks) + len(race_.observations) + len(race_.syncs) == 256
    assert max(abs(number) for number in numbers_of(race_)) == LIMIT


def solve_timed(race_: Race) -> Solution | Conflict:
    started = time.perf_counter()
    result = solve(race_)
    assert time.perf_counter() - started < 1
    return result


def test_a_consistent_race_at_the_limits_is_solved_within_1_second_with_long_chains() -> None:
    race_ = limit_race(contradiction=False)
    solution = solve_timed(race_)
    assert isinstance(solution, Solution)
    assert_proven(race_, solution)
    # gap = (T(B) - C(c31)) + (C(c31) - C(c00)) - (T(A) - C(c00)). B is read with error 7 and A with error 5,
    # and the chain lets C(c31) - C(c00) differ from its true value by 2 for each of the 30 flashes and 1
    # for t30. The true gap is 3, so the gap lies in 3 + [-(7 + 61 + 5), 7 + 61 + 5].
    assert (solution.lower, solution.upper) == (-70, 76)
    # A, B, 30 flashes and the 32 corrections lie on each chain.
    assert len(solution.lower_chain) == len(solution.upper_chain) == 63


def test_a_contradictory_race_at_the_limits_is_solved_within_1_second_with_a_long_conflict() -> None:
    race_ = limit_race(contradiction=True)
    conflict = solve_timed(race_)
    assert isinstance(conflict, Conflict)
    assert conflict_weight(race_, conflict) == -1
    nodes, _ = walk(race_, conflict.chain)
    assert {C(name) for name in LIMIT_CLOCKS} <= set(nodes)


# Every race


@st.composite
def intervals(draw: st.DrawFn) -> tuple[int, int]:
    lo = draw(st.integers(-6, 6))
    return lo, lo + draw(st.integers(0, 4))


@st.composite
def small_races(draw: st.DrawFn) -> Race:
    """Up to three clocks, of which some may observe nothing, and up to three syncs; often contradictory."""
    clock_ids = ("c0", "c1", "c2")[: draw(st.integers(1, 3))]
    clocks = [clock(clock_id, *draw(intervals())) for clock_id in clock_ids]
    events = ["A", "B", *draw(st.lists(st.sampled_from(["A", "B", "F", "c0"]), max_size=3))]
    observations = [
        observation(
            f"o{index}",
            event,
            draw(st.sampled_from(clock_ids)),
            draw(st.integers(-6, 6)),
            draw(st.integers(0, 3)),
        )
        for index, event in enumerate(events)
    ]
    pairs = [(source, target) for source in clock_ids for target in clock_ids if source != target]
    chosen = draw(st.lists(st.sampled_from(pairs), max_size=3)) if pairs else []
    syncs = [
        sync(f"s{index}", source, target, *draw(intervals())) for index, (source, target) in enumerate(chosen)
    ]
    return race(clocks, observations, syncs, query=draw(st.sampled_from([("A", "B"), ("B", "A")])))


@REPRODUCIBLE
@given(small_races())
def test_every_result_is_a_proven_solution_or_a_closed_chain_of_negative_weight(race_: Race) -> None:
    result = solve(race_)
    if isinstance(result, Conflict):
        conflict_weight(race_, result)
    else:
        assert_proven(race_, result)


@REPRODUCIBLE
@given(small_races())
def test_the_same_race_gives_the_same_result(race_: Race) -> None:
    assert solve(race_) == solve(race_)


# Another process, another hash seed

CHILD = """
from domain.races import limit_race, photo_finish
from finishproof.domain.solver import solve

for race_ in (photo_finish(-4, 4), photo_finish(10, 12), limit_race(False), limit_race(True)):
    print(repr(solve(race_)))
"""


def solve_in_process(hash_seed: str) -> str:
    environment = {
        **os.environ,
        "PYTHONHASHSEED": hash_seed,
        "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT / "tests")]),
    }
    completed = subprocess.run(
        [sys.executable, "-c", CHILD], cwd=ROOT, env=environment, capture_output=True, text=True, check=False
    )
    assert completed.returncode == 0, completed.stderr
    return completed.stdout


def test_processes_with_different_hash_seeds_give_the_same_results() -> None:
    first, second = solve_in_process("1"), solve_in_process("2")
    expected = [photo_finish(-4, 4), photo_finish(10, 12), limit_race(False), limit_race(True)]
    assert first == second == "".join(repr(solve(race_)) + "\n" for race_ in expected)
