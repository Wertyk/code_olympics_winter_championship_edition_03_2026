"""Edges of the constraint graph. Expected edges come from the tables of SPEC.md section 5.1, chains and sums
from sections 6.1, 6.2 and 6.5.

An edge from x to y with weight w means value(y) - value(x) <= w.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from itertools import pairwise

from hypothesis import given, settings
from hypothesis import strategies as st

from finishproof.domain.constraints import ZERO, Edge, Node, NodeKind, correction_of, edges_of, time_of
from finishproof.domain.model import MeasurementKind, Race, Scenario, Side, Step

from .races import clock, observation, photo_finish, race, sync

C = correction_of
T = time_of
CLOCK, OBSERVATION, SYNC = MeasurementKind.CLOCK, MeasurementKind.OBSERVATION, MeasurementKind.SYNC
UPPER, LOWER = Side.UPPER, Side.LOWER

# Same cases on every run, and no example database left behind.
REPRODUCIBLE = settings(derandomize=True, database=None, deadline=None, max_examples=400)


def edge_by_step(race_: Race) -> dict[Step, Edge]:
    edges = edges_of(race_)
    by_step = {edge.step: edge for edge in edges}
    assert len(by_step) == len(edges)
    return by_step


def chain(race_: Race, steps: Iterable[tuple[MeasurementKind, str, Side]]) -> list[Edge]:
    by_step = edge_by_step(race_)
    return [by_step[Step(kind, id_, side)] for kind, id_, side in steps]


def connects(edges: Sequence[Edge]) -> bool:
    return all(before.end == after.start for before, after in pairwise(edges))


def total(edges: Iterable[Edge]) -> int:
    return sum(edge.weight for edge in edges)


def edges_of_measurement(race_: Race, kind: MeasurementKind, id_: str) -> set[Edge]:
    return {edge for edge in edges_of(race_) if (edge.step.kind, edge.step.id) == (kind, id_)}


# Nodes


def test_a_clock_and_an_event_of_the_same_name_are_different_nodes() -> None:
    assert C("A") != T("A")
    assert C("A") != ZERO and T("A") != ZERO
    assert C("A") == C("A") and T("A") == T("A")
    assert [ZERO.kind, C("A").kind, T("A").kind] == [NodeKind.ZERO, NodeKind.CORRECTION, NodeKind.TIME]


def test_an_observation_by_a_clock_named_like_its_event_is_not_a_loop() -> None:
    named_alike = race(
        [clock("A", -1, 1), clock("B", -1, 1)],
        [observation("o1", "A", "A", 10, 1), observation("o2", "B", "B", 20, 1)],
    )
    assert edges_of_measurement(named_alike, OBSERVATION, "o1") == {
        Edge(C("A"), T("A"), 11, Step(OBSERVATION, "o1", UPPER)),
        Edge(T("A"), C("A"), -9, Step(OBSERVATION, "o1", LOWER)),
    }


# The race of section 3, every edge by hand


SECTION_3_EDGES = [
    Edge(ZERO, C("left"), 2, Step(CLOCK, "left", UPPER)),
    Edge(C("left"), ZERO, 2, Step(CLOCK, "left", LOWER)),
    Edge(ZERO, C("right"), 2, Step(CLOCK, "right", UPPER)),
    Edge(C("right"), ZERO, 2, Step(CLOCK, "right", LOWER)),
    Edge(C("left"), T("A"), 10001, Step(OBSERVATION, "o1", UPPER)),
    Edge(T("A"), C("left"), -9999, Step(OBSERVATION, "o1", LOWER)),
    Edge(C("right"), T("B"), 10006, Step(OBSERVATION, "o2", UPPER)),
    Edge(T("B"), C("right"), -10004, Step(OBSERVATION, "o2", LOWER)),
    Edge(C("left"), C("right"), 4, Step(SYNC, "s1", UPPER)),
    Edge(C("right"), C("left"), 4, Step(SYNC, "s1", LOWER)),
]


def test_the_race_of_section_3_gives_exactly_these_ten_edges() -> None:
    edges = edges_of(photo_finish())
    assert len(edges) == 10
    assert set(edges) == set(SECTION_3_EDGES)


def test_edges_follow_the_race_file_with_the_upper_edge_of_each_measurement_first() -> None:
    assert list(edges_of(photo_finish())) == SECTION_3_EDGES


def test_equal_races_give_the_same_edges_in_the_same_order() -> None:
    assert edges_of(photo_finish()) == edges_of(photo_finish())
    assert isinstance(edges_of(photo_finish()), tuple)


# Asymmetric bounds, one kind at a time: a swapped sign or a swapped side changes a weight or a direction.


def test_a_clock_correction_from_minus_7_to_3() -> None:
    asymmetric = race(
        [clock("c", -7, 3)], [observation("o1", "A", "c", 0, 0), observation("o2", "B", "c", 0, 0)]
    )
    assert edges_of_measurement(asymmetric, CLOCK, "c") == {
        Edge(ZERO, C("c"), 3, Step(CLOCK, "c", UPPER)),
        Edge(C("c"), ZERO, 7, Step(CLOCK, "c", LOWER)),
    }


def test_an_observation_read_at_minus_2_with_error_5_spans_minus_7_to_3() -> None:
    asymmetric = race(
        [clock("c", 0, 0)], [observation("o1", "A", "c", -2, 5), observation("o2", "B", "c", 10, 2)]
    )
    assert edges_of_measurement(asymmetric, OBSERVATION, "o1") == {
        Edge(C("c"), T("A"), 3, Step(OBSERVATION, "o1", UPPER)),
        Edge(T("A"), C("c"), 7, Step(OBSERVATION, "o1", LOWER)),
    }
    assert edges_of_measurement(asymmetric, OBSERVATION, "o2") == {
        Edge(C("c"), T("B"), 12, Step(OBSERVATION, "o2", UPPER)),
        Edge(T("B"), C("c"), -8, Step(OBSERVATION, "o2", LOWER)),
    }


def test_a_sync_range_from_minus_7_to_3_bounds_target_minus_source() -> None:
    asymmetric = race(
        [clock("l", -9, 9), clock("r", -9, 9)],
        [observation("o1", "A", "l", 0, 0), observation("o2", "B", "r", 0, 0)],
        [sync("s", "l", "r", -7, 3)],
    )
    assert edges_of_measurement(asymmetric, SYNC, "s") == {
        Edge(C("l"), C("r"), 3, Step(SYNC, "s", UPPER)),
        Edge(C("r"), C("l"), 7, Step(SYNC, "s", LOWER)),
    }


# The direction of the signs, shown by chains whose sums pin a time to one value.


def test_a_clock_fixed_at_2_makes_its_events_2_later() -> None:
    fixed = race(
        [clock("c", 2, 2)], [observation("o1", "A", "c", 100, 0), observation("o2", "B", "c", 200, 0)]
    )
    latest = chain(fixed, [(CLOCK, "c", UPPER), (OBSERVATION, "o1", UPPER)])
    earliest = chain(fixed, [(OBSERVATION, "o1", LOWER), (CLOCK, "c", LOWER)])
    assert connects(latest) and (latest[0].start, latest[-1].end) == (ZERO, T("A"))
    assert connects(earliest) and (earliest[0].start, earliest[-1].end) == (T("A"), ZERO)
    # T(A) - 0 <= 102 and 0 - T(A) <= -102.
    assert (total(latest), total(earliest)) == (102, -102)


def test_a_sync_of_3_from_left_to_right_makes_the_events_of_right_3_later() -> None:
    synced = race(
        [clock("left", 0, 0), clock("right", -9, 9)],
        [observation("o1", "A", "right", 100, 0), observation("o2", "B", "left", 100, 0)],
        [sync("s", "left", "right", 3, 3)],
    )
    latest = chain(synced, [(CLOCK, "left", UPPER), (SYNC, "s", UPPER), (OBSERVATION, "o1", UPPER)])
    earliest = chain(synced, [(OBSERVATION, "o1", LOWER), (SYNC, "s", LOWER), (CLOCK, "left", LOWER)])
    assert connects(latest) and (latest[0].start, latest[-1].end) == (ZERO, T("A"))
    assert connects(earliest) and (earliest[0].start, earliest[-1].end) == (T("A"), ZERO)
    assert (total(latest), total(earliest)) == (103, -103)


# Chains of section 6


def test_the_lower_chain_of_section_6_1_proves_a_gap_of_at_least_1() -> None:
    lower = chain(
        photo_finish(-2, 2), [(OBSERVATION, "o2", LOWER), (SYNC, "s1", LOWER), (OBSERVATION, "o1", UPPER)]
    )
    assert [edge.weight for edge in lower] == [-10004, 2, 10001]
    assert connects(lower)
    assert (lower[0].start, lower[-1].end) == (T("B"), T("A"))
    assert total(lower) == -1


def test_the_upper_chain_of_section_6_1_proves_a_gap_of_at_most_9() -> None:
    upper = chain(
        photo_finish(-2, 2), [(OBSERVATION, "o1", LOWER), (SYNC, "s1", UPPER), (OBSERVATION, "o2", UPPER)]
    )
    assert [edge.weight for edge in upper] == [-9999, 2, 10006]
    assert connects(upper)
    assert (upper[0].start, upper[-1].end) == (T("A"), T("B"))
    assert total(upper) == 9


def test_the_conflict_of_section_6_5_is_a_closed_path_of_weight_minus_6() -> None:
    conflict = chain(
        photo_finish(10, 12), [(CLOCK, "right", UPPER), (SYNC, "s1", LOWER), (CLOCK, "left", LOWER)]
    )
    assert [edge.weight for edge in conflict] == [2, -10, 2]
    assert connects(conflict)
    assert conflict[0].start == conflict[-1].end == ZERO
    assert total(conflict) == -6


# Sharing and not merging


def test_observations_by_one_clock_start_from_the_same_correction() -> None:
    one_clock = race(
        [clock("c", -50, 50)], [observation("o1", "A", "c", 10000, 1), observation("o2", "B", "c", 10005, 1)]
    )
    by_step = edge_by_step(one_clock)
    first, second = by_step[Step(OBSERVATION, "o1", UPPER)], by_step[Step(OBSERVATION, "o2", UPPER)]
    assert first.start == second.start == by_step[Step(CLOCK, "c", UPPER)].end == C("c")
    nodes = {node for edge in edges_of(one_clock) for node in (edge.start, edge.end)}
    assert nodes == {ZERO, C("c"), T("A"), T("B")}


def test_a_shared_correction_cancels_from_the_chains_of_section_6_2() -> None:
    one_clock = race(
        [clock("c", -50, 50)], [observation("o1", "A", "c", 10000, 1), observation("o2", "B", "c", 10005, 1)]
    )
    upper = chain(one_clock, [(OBSERVATION, "o1", LOWER), (OBSERVATION, "o2", UPPER)])
    lower = chain(one_clock, [(OBSERVATION, "o2", LOWER), (OBSERVATION, "o1", UPPER)])
    assert connects(upper) and connects(lower)
    # gap <= 7 and gap >= 3, as in section 6.2: [3, 7].
    assert (total(upper), total(lower)) == (7, -3)


def test_two_observations_of_one_event_stay_two_pairs_of_edges() -> None:
    twice = race(
        [clock("c", -3, 3)],
        [
            observation("o1", "A", "c", 10000, 1),
            observation("o2", "A", "c", 10001, 1),
            observation("o3", "B", "c", 10003, 1),
        ],
    )
    assert len(edges_of(twice)) == 2 * (1 + 3)
    observed_a = edges_of_measurement(twice, OBSERVATION, "o1")
    observed_a |= edges_of_measurement(twice, OBSERVATION, "o2")
    assert observed_a == {
        Edge(C("c"), T("A"), 10001, Step(OBSERVATION, "o1", UPPER)),
        Edge(T("A"), C("c"), -9999, Step(OBSERVATION, "o1", LOWER)),
        Edge(C("c"), T("A"), 10002, Step(OBSERVATION, "o2", UPPER)),
        Edge(T("A"), C("c"), -10000, Step(OBSERVATION, "o2", LOWER)),
    }


def test_identical_measurements_are_never_merged() -> None:
    twins = race(
        [clock("l", 0, 0), clock("r", 0, 0)],
        [
            observation("o1", "A", "l", 10, 1),
            observation("o2", "A", "l", 10, 1),
            observation("o3", "B", "r", 10, 1),
        ],
        [sync("s1", "l", "r", -1, 1), sync("s2", "l", "r", -1, 1)],
    )
    edges = edges_of(twins)
    assert len(edges) == 2 * (2 + 3 + 2)
    assert Counter((edge.start, edge.end, edge.weight) for edge in edges)[(C("l"), T("A"), 11)] == 2
    assert Counter((edge.start, edge.end, edge.weight) for edge in edges)[(C("l"), C("r"), 1)] == 2


# For any scenario, an edge holds exactly when its half of the measurement holds.

CLOCK_IDS = ("c0", "c1", "c2")
# One event shares its name with a clock.
EXTRA_EVENTS = ("A", "B", "F", "c0")
small = st.integers(-6, 6)


@st.composite
def intervals(draw: st.DrawFn) -> tuple[int, int]:
    lo = draw(small)
    return lo, lo + draw(st.integers(0, 4))


@st.composite
def small_races(draw: st.DrawFn) -> Race:
    clock_ids = CLOCK_IDS[: draw(st.integers(1, len(CLOCK_IDS)))]
    clocks = [clock(clock_id, *draw(intervals())) for clock_id in clock_ids]
    events = ["A", "B", *draw(st.lists(st.sampled_from(EXTRA_EVENTS), max_size=3))]
    observations = []
    for index, event in enumerate(events):
        clock_id = draw(st.sampled_from(clock_ids))
        observations.append(observation(f"o{index}", event, clock_id, draw(small), draw(st.integers(0, 3))))
    pairs = [(source, target) for source in clock_ids for target in clock_ids if source != target]
    chosen = draw(st.lists(st.sampled_from(pairs), max_size=3)) if pairs else []
    syncs = [
        sync(f"s{index}", source, target, *draw(intervals())) for index, (source, target) in enumerate(chosen)
    ]
    return race(clocks, observations, syncs, query=draw(st.sampled_from([("A", "B"), ("B", "A")])))


@st.composite
def races_with_scenarios(draw: st.DrawFn) -> tuple[Race, Scenario]:
    drawn = draw(small_races())
    corrections = {one.id: draw(st.integers(-12, 12)) for one in drawn.clocks}
    times = {event: draw(st.integers(-25, 25)) for event in drawn.events}
    return drawn, Scenario(corrections, times)


def value(node: Node, scenario: Scenario) -> int:
    if node.kind is NodeKind.CORRECTION:
        return scenario.corrections[node.name]
    if node.kind is NodeKind.TIME:
        return scenario.times[node.name]
    return 0


def edge_holds(edge: Edge, scenario: Scenario) -> bool:
    return value(edge.end, scenario) - value(edge.start, scenario) <= edge.weight


def half_holds(race_: Race, step: Step, scenario: Scenario) -> bool:
    """The inequality of SPEC.md section 2 for this measurement, upper or lower half only."""
    corrections, times = scenario.corrections, scenario.times
    if step.kind is CLOCK:
        (measured,) = [one for one in race_.clocks if one.id == step.id]
        lo, hi = measured.correction.lo, measured.correction.hi
        middle = corrections[measured.id]
    elif step.kind is OBSERVATION:
        (seen,) = [one for one in race_.observations if one.id == step.id]
        lo, hi = seen.reading - seen.error, seen.reading + seen.error
        middle = times[seen.event] - corrections[seen.clock]
    else:
        (synced,) = [one for one in race_.syncs if one.id == step.id]
        lo, hi = synced.range.lo, synced.range.hi
        middle = corrections[synced.target] - corrections[synced.source]
    return middle <= hi if step.side is UPPER else lo <= middle


def all_steps(race_: Race) -> Counter[Step]:
    measurements = (
        [(CLOCK, one.id) for one in race_.clocks]
        + [(OBSERVATION, one.id) for one in race_.observations]
        + [(SYNC, one.id) for one in race_.syncs]
    )
    return Counter(Step(kind, id_, side) for kind, id_ in measurements for side in (UPPER, LOWER))


@REPRODUCIBLE
@given(races_with_scenarios())
def test_an_edge_holds_in_a_scenario_exactly_when_its_half_of_the_measurement_holds(
    drawn: tuple[Race, Scenario],
) -> None:
    race_, scenario = drawn
    for edge in edges_of(race_):
        assert edge_holds(edge, scenario) == half_holds(race_, edge.step, scenario), edge


@REPRODUCIBLE
@given(small_races())
def test_every_measurement_gives_one_upper_and_one_lower_edge(race_: Race) -> None:
    assert Counter(edge.step for edge in edges_of(race_)) == all_steps(race_)
