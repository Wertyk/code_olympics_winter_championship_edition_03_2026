"""The race model. Its rules come from SPEC.md section 3, `with_sync_limit` from sections 7 and 8.

Locations use the field names of the race file, so the list of syncs is `sync`, not `syncs`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest

from finishproof.domain.model import (
    Clock,
    Interval,
    MeasurementKind,
    Observation,
    Query,
    Race,
    RaceRule,
    RaceRuleError,
    Scenario,
    Side,
    Step,
    Sync,
    UnknownSyncError,
    Verdict,
)

from .races import clock, observation, photo_finish, race, sync

Location = tuple[str | int, ...]

# The race of SPEC.md section 3 with a third clock and a second sync, so that a change can hit the wrong one.
TWO_SYNCS = race(
    [clock("left", -2, 2), clock("right", -2, 2), clock("spare", -9, 9)],
    [observation("o1", "A", "left", 10000, 1), observation("o2", "B", "right", 10005, 1)],
    [sync("s1", "left", "right", -4, 4), sync("s2", "right", "spare", -6, 1)],
)


def rule_error(
    clocks: Sequence[Clock],
    observations: Sequence[Observation],
    syncs: Sequence[Sync] = (),
    query: tuple[str, str] = ("A", "B"),
) -> tuple[RaceRule, Location]:
    with pytest.raises(RaceRuleError) as caught:
        race(clocks, observations, syncs, query)
    return caught.value.rule, caught.value.location


# The vocabulary


def test_verdict_has_exactly_the_seven_names_of_section_4() -> None:
    assert [verdict.name for verdict in Verdict] == [
        "A_PROVEN",
        "B_PROVEN",
        "TIE_PROVEN",
        "A_OR_TIE",
        "B_OR_TIE",
        "UNDECIDED",
        "INCONSISTENT",
    ]
    assert all(verdict.value == verdict.name for verdict in Verdict)


def test_step_kinds_and_sides_carry_the_words_of_the_certificate() -> None:
    assert [kind.value for kind in MeasurementKind] == ["clock", "observation", "sync"]
    assert [side.value for side in Side] == ["upper", "lower"]


def test_race_rule_has_one_member_for_each_rule_of_the_race_as_a_whole() -> None:
    assert [rule.name for rule in RaceRule] == ["DUPLICATE_ID", "INTERVAL", "REFERENCE", "SYNC", "QUERY"]


def test_a_race_cannot_be_changed_after_it_was_checked() -> None:
    checked = photo_finish()
    with pytest.raises(FrozenInstanceError):
        checked.query = Query("B", "A")  # type: ignore[misc]


def test_lists_given_to_a_race_are_kept_as_tuples_so_they_cannot_change_later() -> None:
    clocks = [clock("c", 0, 0)]
    observations = [observation("o1", "A", "c", 1, 0), observation("o2", "B", "c", 2, 0)]
    built = Race(clocks, observations, [], Query("A", "B"))  # type: ignore[arg-type]
    clocks.append(clock("c", 5, 4))
    assert built.clocks == (clock("c", 0, 0),)
    assert isinstance(built.observations, tuple)
    assert isinstance(built.syncs, tuple)


def test_the_mappings_of_a_scenario_cannot_be_changed() -> None:
    scenario = Scenario({"left": 2, "right": 0}, {"A": 10003, "B": 10004})
    with pytest.raises(TypeError):
        scenario.times["B"] = 0  # type: ignore[index]
    with pytest.raises(TypeError):
        scenario.corrections["extra"] = 1  # type: ignore[index]
    with pytest.raises(TypeError):
        del scenario.times["A"]  # type: ignore[attr-defined]
    assert scenario == Scenario({"left": 2, "right": 0}, {"A": 10003, "B": 10004})


def test_a_scenario_keeps_a_copy_of_the_dictionaries_passed_in() -> None:
    corrections, times = {"left": 2, "right": 0}, {"A": 10003, "B": 10004}
    scenario = Scenario(corrections, times)
    corrections["left"] = 99
    times["C"] = 5
    assert dict(scenario.corrections) == {"left": 2, "right": 0}
    assert dict(scenario.times) == {"A": 10003, "B": 10004}


def test_scenarios_with_the_same_values_are_equal_whatever_mapping_they_were_given() -> None:
    assert Scenario({"c": 1}, {"A": 2}) == Scenario(Scenario({"c": 1}, {"A": 2}).corrections, {"A": 2})
    assert Scenario({"c": 1}, {"A": 2}) != Scenario({"c": 1}, {"A": 3})


def test_events_are_the_distinct_observed_names_in_order_of_appearance() -> None:
    observed = race(
        [clock("c", 0, 0)],
        [
            observation("o1", "B", "c", 1, 0),
            observation("o2", "F", "c", 2, 0),
            observation("o3", "B", "c", 3, 0),
            observation("o4", "A", "c", 4, 0),
        ],
    )
    assert observed.events == ("B", "F", "A")


# Races that keep every rule


def test_the_race_of_section_3_is_valid() -> None:
    built = photo_finish()
    assert [one.id for one in built.clocks] == ["left", "right"]
    assert built.query == Query("A", "B")


def test_the_same_identifier_in_different_lists_and_as_an_event_is_allowed() -> None:
    shared = race(
        [clock("x", -1, 1), clock("y", -1, 1)],
        [observation("x", "x", "x", 10, 1), observation("y", "B", "y", 20, 1)],
        [sync("x", "x", "y", -1, 1)],
        query=("x", "B"),
    )
    assert shared.events == ("x", "B")


def test_events_outside_the_query_and_clocks_without_observations_are_allowed() -> None:
    wider = race(
        [clock("left", -50, 50), clock("right", -50, 50), clock("idle", 0, 0)],
        [
            observation("o1", "A", "left", 10000, 1),
            observation("o2", "B", "right", 10005, 1),
            observation("f1", "F", "left", 5000, 0),
            observation("f2", "F", "right", 5003, 0),
        ],
    )
    assert wider.events == ("A", "B", "F")


def test_intervals_of_one_value_and_an_error_of_zero_are_accepted() -> None:
    edge = race(
        [clock("l", 3, 3), clock("r", -1, -1)],
        [observation("o1", "A", "l", 10, 0), observation("o2", "B", "r", 10, 0)],
        [sync("s", "l", "r", 7, 7)],
    )
    assert edge.clocks[0].correction == Interval(3, 3)
    assert edge.syncs[0].range == Interval(7, 7)


def test_numbers_beyond_the_limits_of_a_file_are_not_checked_by_the_model() -> None:
    huge = 2_000_000_000_000
    wide = race(
        [clock("l", -huge, huge), clock("r", -huge, huge)],
        [observation("o1", "A", "l", -huge, huge), observation("o2", "B", "r", huge, huge)],
        [sync("s", "l", "r", -huge, huge)],
    )
    assert wide.syncs[0].range == Interval(-huge, huge)


# Each rule, with its location


@pytest.mark.parametrize(
    ("clocks", "observations", "syncs", "location"),
    [
        pytest.param(
            [clock("left", 0, 0), clock("right", 0, 0), clock("left", 1, 1)],
            [observation("o1", "A", "left", 1, 0), observation("o2", "B", "right", 2, 0)],
            [],
            ("clocks", 2, "id"),
            id="clock",
        ),
        pytest.param(
            [clock("c", 0, 0)],
            [observation("o1", "A", "c", 1, 0), observation("o1", "B", "c", 2, 0)],
            [],
            ("observations", 1, "id"),
            id="observation",
        ),
        pytest.param(
            [clock("l", 0, 0), clock("r", 0, 0)],
            [observation("o1", "A", "l", 1, 0), observation("o2", "B", "r", 2, 0)],
            [sync("s", "l", "r", 0, 0), sync("t", "r", "l", 0, 0), sync("s", "r", "l", 0, 0)],
            ("sync", 2, "id"),
            id="sync",
        ),
    ],
)
def test_an_identifier_used_twice_in_one_list_is_reported_at_its_second_use(
    clocks: list[Clock], observations: list[Observation], syncs: list[Sync], location: Location
) -> None:
    assert rule_error(clocks, observations, syncs) == (RaceRule.DUPLICATE_ID, location)


def test_identifiers_differing_only_in_case_are_different() -> None:
    cased = race(
        [clock("c", 0, 0), clock("C", 0, 0)],
        [observation("o", "A", "c", 1, 0), observation("O", "B", "C", 2, 0)],
    )
    assert len(cased.clocks) == 2


@pytest.mark.parametrize(
    ("clocks", "observations", "syncs", "location"),
    [
        pytest.param(
            [clock("l", 0, 0), clock("r", 3, 2)],
            [observation("o1", "A", "l", 1, 0), observation("o2", "B", "r", 2, 0)],
            [],
            ("clocks", 1, "correction"),
            id="clock correction",
        ),
        pytest.param(
            [clock("l", 0, 0), clock("r", 0, 0)],
            [observation("o1", "A", "l", 1, 0), observation("o2", "B", "r", 2, 0)],
            [sync("s", "l", "r", -1, 1), sync("t", "l", "r", 1, 0)],
            ("sync", 1, "range"),
            id="sync range",
        ),
        pytest.param(
            [clock("c", 0, 0)],
            [observation("o1", "A", "c", 1, 0), observation("o2", "B", "c", 2, -1)],
            [],
            ("observations", 1, "error"),
            id="negative error",
        ),
    ],
)
def test_an_empty_interval_or_a_negative_error_is_an_interval_error(
    clocks: list[Clock], observations: list[Observation], syncs: list[Sync], location: Location
) -> None:
    assert rule_error(clocks, observations, syncs) == (RaceRule.INTERVAL, location)


@pytest.mark.parametrize(
    ("clocks", "observations", "syncs", "query", "location"),
    [
        pytest.param(
            [clock("left", 0, 0)],
            [observation("o1", "A", "left", 1, 0), observation("o2", "B", "Left", 2, 0)],
            [],
            ("A", "B"),
            ("observations", 1, "clock"),
            id="clock of an observation",
        ),
        pytest.param(
            [clock("l", 0, 0), clock("r", 0, 0)],
            [observation("o1", "A", "l", 1, 0), observation("o2", "B", "r", 2, 0)],
            [sync("s", "x", "r", 0, 0)],
            ("A", "B"),
            ("sync", 0, "from"),
            id="from of a sync",
        ),
        pytest.param(
            [clock("l", 0, 0), clock("r", 0, 0)],
            [observation("o1", "A", "l", 1, 0), observation("o2", "B", "r", 2, 0)],
            [sync("s", "l", "r", 0, 0), sync("t", "l", "x", 0, 0)],
            ("A", "B"),
            ("sync", 1, "to"),
            id="to of a sync",
        ),
        pytest.param(
            [clock("c", 0, 0)],
            [observation("o1", "A", "c", 1, 0), observation("o2", "B", "c", 2, 0)],
            [],
            ("Z", "B"),
            ("query", 0),
            id="first event of the query",
        ),
        pytest.param(
            [clock("c", 0, 0)],
            [observation("o1", "A", "c", 1, 0), observation("o2", "B", "c", 2, 0)],
            [],
            ("A", "b"),
            ("query", 1),
            id="second event of the query differs in case",
        ),
        pytest.param(
            [clock("c", 0, 0)],
            [observation("o1", "A", "c", 1, 0), observation("o2", "B", "c", 2, 0)],
            [],
            ("A", "c"),
            ("query", 1),
            id="a clock is not an event",
        ),
        pytest.param(
            [],
            [],
            [],
            ("A", "B"),
            ("query", 0),
            id="empty race",
        ),
    ],
)
def test_an_unknown_clock_or_an_unobserved_event_is_a_reference_error(
    clocks: list[Clock],
    observations: list[Observation],
    syncs: list[Sync],
    query: tuple[str, str],
    location: Location,
) -> None:
    assert rule_error(clocks, observations, syncs, query) == (RaceRule.REFERENCE, location)


def test_a_sync_from_a_clock_to_itself_is_a_sync_error_at_its_target() -> None:
    clocks = [clock("l", 0, 0), clock("r", 0, 0)]
    observations = [observation("o1", "A", "l", 1, 0), observation("o2", "B", "r", 2, 0)]
    syncs = [sync("s", "l", "r", 0, 0), sync("t", "r", "r", 0, 0)]
    assert rule_error(clocks, observations, syncs) == (RaceRule.SYNC, ("sync", 1, "to"))


def test_a_query_naming_one_event_twice_is_a_query_error_at_its_second_event() -> None:
    clocks = [clock("c", 0, 0)]
    observations = [observation("o1", "A", "c", 1, 0), observation("o2", "B", "c", 2, 0)]
    assert rule_error(clocks, observations, [], ("A", "A")) == (RaceRule.QUERY, ("query", 1))


def test_a_rule_error_carries_an_explanation() -> None:
    with pytest.raises(RaceRuleError) as caught:
        race([clock("c", 1, 0)], [observation("o1", "A", "c", 1, 0), observation("o2", "B", "c", 2, 0)])
    assert caught.value.explanation
    assert str(caught.value) == caught.value.explanation


# With several violations, the rules are checked in the order of the table of SPEC.md section 3.3 and each
# rule in the order of the race file, so one race always gives the same error.


def test_a_duplicate_identifier_is_reported_before_every_other_rule() -> None:
    clocks = [clock("c", 1, 0), clock("c", 0, 0)]
    observations = [observation("o1", "A", "x", 1, -1)]
    syncs = [sync("s", "c", "c", 0, 0)]
    assert rule_error(clocks, observations, syncs, ("A", "A")) == (RaceRule.DUPLICATE_ID, ("clocks", 1, "id"))


def test_an_interval_error_is_reported_before_a_reference_a_sync_or_a_query_error() -> None:
    clocks = [clock("c", 0, 0)]
    observations = [observation("o1", "A", "x", 1, 0), observation("o2", "B", "c", 2, -1)]
    syncs = [sync("s", "c", "c", 0, 0)]
    expected = (RaceRule.INTERVAL, ("observations", 1, "error"))
    assert rule_error(clocks, observations, syncs, ("A", "A")) == expected


def test_a_reference_error_is_reported_before_a_sync_or_a_query_error() -> None:
    clocks = [clock("c", 0, 0)]
    observations = [observation("o1", "A", "c", 1, 0)]
    syncs = [sync("s", "c", "c", 0, 0), sync("t", "c", "x", 0, 0)]
    assert rule_error(clocks, observations, syncs, ("A", "A")) == (RaceRule.REFERENCE, ("sync", 1, "to"))


def test_a_sync_error_is_reported_before_a_query_error() -> None:
    clocks = [clock("c", 0, 0)]
    observations = [observation("o1", "A", "c", 1, 0)]
    syncs = [sync("s", "c", "c", 0, 0)]
    assert rule_error(clocks, observations, syncs, ("A", "A")) == (RaceRule.SYNC, ("sync", 0, "to"))


def test_the_first_violation_in_the_race_file_is_reported() -> None:
    clocks = [clock("c", 0, 0)]
    observations = [
        observation("o1", "A", "c", 1, 0),
        observation("o2", "B", "y", 2, 0),
        observation("o3", "B", "x", 2, 0),
    ]
    expected = (RaceRule.REFERENCE, ("observations", 1, "clock"))
    assert rule_error(clocks, observations, [], ("A", "Z")) == expected


# with_sync_limit


def test_with_sync_limit_replaces_the_range_of_that_sync_by_minus_k_to_k() -> None:
    limited = TWO_SYNCS.with_sync_limit("s2", 3)
    assert limited.syncs[1] == sync("s2", "right", "spare", -3, 3)


def test_with_sync_limit_changes_nothing_else() -> None:
    limited = TWO_SYNCS.with_sync_limit("s2", 3)
    assert limited.clocks == TWO_SYNCS.clocks
    assert limited.observations == TWO_SYNCS.observations
    assert limited.syncs[0] == TWO_SYNCS.syncs[0]
    assert len(limited.syncs) == 2
    assert limited.query == TWO_SYNCS.query


def test_with_sync_limit_leaves_the_original_race_as_it_was() -> None:
    before = race(TWO_SYNCS.clocks, TWO_SYNCS.observations, TWO_SYNCS.syncs)
    TWO_SYNCS.with_sync_limit("s1", 0)
    assert TWO_SYNCS == before
    assert TWO_SYNCS.syncs[0].range == Interval(-4, 4)


@pytest.mark.parametrize("k", [0, 1, 2_000_000_000_000])
def test_with_sync_limit_accepts_a_limit_from_zero_to_beyond_any_file(k: int) -> None:
    assert photo_finish().with_sync_limit("s1", k).syncs[0].range == Interval(-k, k)


def test_with_sync_limit_of_an_unknown_sync_raises_unknown_sync_error() -> None:
    with pytest.raises(UnknownSyncError) as caught:
        TWO_SYNCS.with_sync_limit("S1", 2)
    assert caught.value.sync_id == "S1"


def test_with_sync_limit_does_not_take_the_identifier_of_a_clock_or_an_observation() -> None:
    for other in ("left", "o1"):
        with pytest.raises(UnknownSyncError):
            TWO_SYNCS.with_sync_limit(other, 2)


def test_with_sync_limit_below_zero_gives_an_empty_range_which_is_an_interval_error() -> None:
    with pytest.raises(RaceRuleError) as caught:
        TWO_SYNCS.with_sync_limit("s2", -1)
    assert (caught.value.rule, caught.value.location) == (RaceRule.INTERVAL, ("sync", 1, "range"))


# Plain data only. A subclass can redefine comparison, hashing or arithmetic, and the review got false
# certificates accepted with such values, so every field takes its exact type and nothing derived from it.


class NeverUnequal(int):
    """An integer for which `!=` always answers False."""

    def __ne__(self, other: object) -> bool:
        return False

    __hash__ = int.__hash__


class ShiftingHash(str):
    """A string whose hash changes from one look-up to the next."""

    calls = 0

    def __hash__(self) -> int:
        ShiftingHash.calls += 1
        return ShiftingHash.calls


NOT_INTEGERS = [
    pytest.param(True, id="True"),
    pytest.param(False, id="False"),
    pytest.param(NeverUnequal(1), id="int subclass"),
    pytest.param(Decimal(1), id="Decimal"),
    pytest.param(1.0, id="float"),
    pytest.param("1", id="str"),
    pytest.param(None, id="None"),
]
NOT_STRINGS = [
    pytest.param(ShiftingHash("A"), id="str subclass"),
    pytest.param(b"A", id="bytes"),
    pytest.param(1, id="int"),
    pytest.param(None, id="None"),
]


def refused(kind: Callable[..., object], *values: object) -> None:
    with pytest.raises(TypeError):
        kind(*values)


@pytest.mark.parametrize("value", NOT_INTEGERS)
def test_an_interval_takes_only_integers_at_both_ends(value: object) -> None:
    refused(Interval, value, 1)
    refused(Interval, 0, value)


@pytest.mark.parametrize("value", NOT_INTEGERS)
def test_an_observation_takes_only_integers_for_its_reading_and_its_error(value: object) -> None:
    refused(Observation, "o1", "A", "c", value, 0)
    refused(Observation, "o1", "A", "c", 0, value)


@pytest.mark.parametrize("value", NOT_STRINGS)
@pytest.mark.parametrize(
    ("kind", "values"),
    [
        pytest.param(Clock, (Interval(0, 0),), id="clock id"),
        pytest.param(Observation, ("A", "c", 0, 0), id="observation id"),
        pytest.param(Sync, ("l", "r", Interval(0, 0)), id="sync id"),
        pytest.param(Query, ("B",), id="first event of the query"),
    ],
)
def test_the_first_name_of_each_type_takes_only_a_string(
    kind: Callable[..., object], values: tuple[object, ...], value: object
) -> None:
    refused(kind, value, *values)


@pytest.mark.parametrize("value", NOT_STRINGS)
def test_every_other_name_of_the_model_takes_only_a_string(value: object) -> None:
    refused(Observation, "o1", value, "c", 0, 0)
    refused(Observation, "o1", "A", value, 0, 0)
    refused(Sync, "s1", value, "r", Interval(0, 0))
    refused(Sync, "s1", "l", value, Interval(0, 0))
    refused(Query, "A", value)
    refused(Step, MeasurementKind.SYNC, value, Side.UPPER)


class WiderInterval(Interval):  # type: ignore[misc]
    """An interval with something added, which the model has no use for."""

    @property
    def width(self) -> int:
        return self.hi - self.lo + 1


@pytest.mark.parametrize(
    "correction",
    [
        pytest.param((0, 0), id="tuple"),
        pytest.param([0, 0], id="list"),
        pytest.param(WiderInterval(0, 0), id="subclass"),
    ],
)
def test_a_clock_and_a_sync_take_only_an_interval_of_the_model(correction: object) -> None:
    refused(Clock, "c", correction)
    refused(Sync, "s1", "l", "r", correction)


def test_a_step_takes_only_the_enums_of_its_kind_and_side() -> None:
    refused(Step, "sync", "s1", Side.UPPER)
    refused(Step, MeasurementKind.SYNC, "s1", "upper")
    refused(Step, Side.UPPER, "s1", MeasurementKind.SYNC)


@pytest.mark.parametrize("value", NOT_INTEGERS)
def test_a_scenario_takes_only_integers_as_values(value: object) -> None:
    refused(Scenario, {"c": value}, {"A": 0})
    refused(Scenario, {"c": 0}, {"A": value})


@pytest.mark.parametrize("name", NOT_STRINGS)
def test_a_scenario_takes_only_strings_as_names(name: object) -> None:
    refused(Scenario, {name: 0}, {"A": 0})
    refused(Scenario, {"c": 0}, {name: 0})


@pytest.mark.parametrize(
    "values", [pytest.param([("c", 0)], id="list of pairs"), pytest.param(None, id="None")]
)
def test_a_scenario_takes_only_mappings(values: object) -> None:
    refused(Scenario, values, {"A": 0})
    refused(Scenario, {"c": 0}, values)


def test_a_race_takes_only_clocks_observations_syncs_and_a_query_of_the_model() -> None:
    valid = photo_finish()
    refused(Race, ((-2, 2),), valid.observations, valid.syncs, valid.query)
    refused(Race, valid.clocks, (*valid.observations, "o3"), valid.syncs, valid.query)
    refused(Race, valid.clocks, valid.observations, (None,), valid.query)
    refused(Race, valid.clocks, valid.observations, valid.syncs, ("A", "B"))


@pytest.mark.parametrize("k", NOT_INTEGERS)
def test_with_sync_limit_takes_only_an_integer_limit(k: object) -> None:
    refused(photo_finish().with_sync_limit, "s1", k)


@pytest.mark.parametrize("sync_id", NOT_STRINGS)
def test_with_sync_limit_takes_only_a_string_as_the_sync(sync_id: object) -> None:
    refused(photo_finish().with_sync_limit, sync_id, 1)


def test_the_types_of_the_model_are_marked_final() -> None:
    for kind in (Interval, Clock, Observation, Sync, Query, Scenario, Step, Race):
        assert getattr(kind, "__final__", False) is True, kind.__name__
