"""Changes to a race whose effect on the answer follows from the model of SPEC.md section 2 alone.

Each change is made to a race file and both races are audited; nothing here asks the oracle. An answer is the
verdict, the gap and the possible outcomes. The recorded lead is compared where the change keeps one
observation of each event, because only then does section 4 define it on both sides.
"""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from finishproof.application.audit import AuditReport, audit
from finishproof.domain.model import Interval, Verdict
from finishproof.domain.verdict import Outcome

from ..strategies import RaceFile, race_files, race_from_file

REPRODUCIBLE = settings(derandomize=True, database=None, deadline=None, max_examples=500)

MIRRORED = {
    Verdict.A_PROVEN: Verdict.B_PROVEN,
    Verdict.B_PROVEN: Verdict.A_PROVEN,
    Verdict.TIE_PROVEN: Verdict.TIE_PROVEN,
    Verdict.A_OR_TIE: Verdict.B_OR_TIE,
    Verdict.B_OR_TIE: Verdict.A_OR_TIE,
    Verdict.UNDECIDED: Verdict.UNDECIDED,
    Verdict.INCONSISTENT: Verdict.INCONSISTENT,
}
EXCHANGED = {Outcome.A: Outcome.B, Outcome.TIE: Outcome.TIE, Outcome.B: Outcome.A}

# Valid identifiers, among them names that the races use elsewhere, so that a clock may be renamed to the
# name of an event or a measurement to the name of a clock.
NAMES = ("A", "B", "F", "p", "q", "r", "o0", "s1", "x.2", "Z-9_z", "0")


def answer(report: AuditReport) -> tuple[Any, ...]:
    return report.verdict, report.gap, report.possible


def full_answer(report: AuditReport) -> tuple[Any, ...]:
    return *answer(report), report.recorded_lead


def audited(race_file: RaceFile) -> AuditReport:
    return audit(race_from_file(race_file))


def with_lists(race_file: RaceFile, **lists: list[dict[str, Any]]) -> RaceFile:
    return {**race_file, **lists}


def contains(outer: Interval, inner: Interval) -> bool:
    return outer.lo <= inner.lo and inner.hi <= outer.hi


# Swapping the query


@REPRODUCIBLE
@given(race_files())
def test_swapping_the_query_turns_the_gap_into_minus_upper_to_minus_lower_and_exchanges_a_and_b(
    race_file: RaceFile,
) -> None:
    before = audited(race_file)
    after = audited({**race_file, "query": race_file["query"][::-1]})
    assert after.verdict is MIRRORED[before.verdict]
    assert after.gap == (None if before.gap is None else Interval(-before.gap.hi, -before.gap.lo))
    assert set(after.possible) == {EXCHANGED[outcome] for outcome in before.possible}
    assert after.recorded_lead == (None if before.recorded_lead is None else -before.recorded_lead)


# Adding a constant to every reading


@REPRODUCIBLE
@given(race_files(), st.integers(-(10**12), 10**12))
def test_adding_one_constant_to_all_readings_changes_nothing(race_file: RaceFile, constant: int) -> None:
    moved = [{**one, "reading": one["reading"] + constant} for one in race_file["observations"]]
    assert full_answer(audited(with_lists(race_file, observations=moved))) == full_answer(audited(race_file))


# Reordering and renaming


@REPRODUCIBLE
@given(race_files(), st.data())
def test_reordering_the_lists_changes_neither_the_verdict_nor_the_gap(
    race_file: RaceFile, data: st.DataObject
) -> None:
    reordered = with_lists(
        race_file,
        clocks=data.draw(st.permutations(race_file["clocks"])),
        observations=data.draw(st.permutations(race_file["observations"])),
        sync=data.draw(st.permutations(race_file["sync"])),
    )
    assert full_answer(audited(reordered)) == full_answer(audited(race_file))


def renamed(race_file: RaceFile, clocks: dict[str, str], events: dict[str, str], ids: list[str]) -> RaceFile:
    """Clocks and events renamed by the two maps, observations and syncs by `ids` in order of the list."""
    observations = [
        {**one, "id": new_id, "event": events[one["event"]], "clock": clocks[one["clock"]]}
        for one, new_id in zip(race_file["observations"], ids, strict=False)
    ]
    syncs = [
        {**one, "id": new_id, "from": clocks[one["from"]], "to": clocks[one["to"]]}
        for one, new_id in zip(race_file["sync"], ids, strict=False)
    ]
    return {
        **race_file,
        "clocks": [{**one, "id": clocks[one["id"]]} for one in race_file["clocks"]],
        "observations": observations,
        "sync": syncs,
        "query": [events[event] for event in race_file["query"]],
    }


@REPRODUCIBLE
@given(race_files(), st.data())
def test_renaming_clocks_events_and_measurements_changes_neither_the_verdict_nor_the_gap(
    race_file: RaceFile, data: st.DataObject
) -> None:
    clock_ids = [one["id"] for one in race_file["clocks"]]
    events = list(dict.fromkeys(one["event"] for one in race_file["observations"]))
    clocks = dict(zip(clock_ids, data.draw(st.permutations(NAMES)), strict=False))
    names = dict(zip(events, data.draw(st.permutations(NAMES)), strict=False))
    ids = data.draw(st.permutations(NAMES))
    assert full_answer(audited(renamed(race_file, clocks, names, ids))) == full_answer(audited(race_file))


# Widening and narrowing one measurement


def measurements(race_file: RaceFile) -> list[tuple[str, int, str]]:
    """Every interval or error of the race: the list, the position in it and the field."""
    return [
        *(("clocks", index, "correction") for index in range(len(race_file["clocks"]))),
        *(("observations", index, "error") for index in range(len(race_file["observations"]))),
        *(("sync", index, "range") for index in range(len(race_file["sync"]))),
    ]


def changed(race_file: RaceFile, where: tuple[str, int, str], below: int, above: int) -> RaceFile:
    """The race with one interval stretched by `below` and `above`, or one error by their sum.

    Negative amounts narrow instead.
    """
    name, index, field = where
    one = race_file[name][index]
    if field == "error":
        value: int | list[int] = one["error"] + below + above
    else:
        value = [one[field][0] - below, one[field][1] + above]
    items = list(race_file[name])
    items[index] = {**one, field: value}
    return {**race_file, name: items}


def width(race_file: RaceFile, where: tuple[str, int, str]) -> int:
    """How much the interval or the error can shrink: hi - lo, or the error itself."""
    name, index, field = where
    value: int | list[int] = race_file[name][index][field]
    return value if isinstance(value, int) else value[1] - value[0]


@REPRODUCIBLE
@given(race_files(), st.data())
def test_widening_any_one_interval_or_error_of_a_consistent_race_never_narrows_the_gap(
    race_file: RaceFile, data: st.DataObject
) -> None:
    before = audited(race_file)
    assume(before.gap is not None)
    where = data.draw(st.sampled_from(measurements(race_file)))
    after = audited(changed(race_file, where, data.draw(st.integers(0, 3)), data.draw(st.integers(0, 3))))
    assert before.gap is not None
    assert after.gap is not None, "every scenario of the narrower race is one of the wider race"
    assert contains(after.gap, before.gap)


@REPRODUCIBLE
@given(race_files(), st.data())
def test_narrowing_any_one_interval_or_error_never_widens_the_gap_but_may_make_the_race_inconsistent(
    race_file: RaceFile, data: st.DataObject
) -> None:
    where = data.draw(st.sampled_from(measurements(race_file)))
    from_below = data.draw(st.integers(0, width(race_file, where)))
    if where[2] == "error":
        from_above = 0
    else:
        from_above = data.draw(st.integers(0, width(race_file, where) - from_below))
    before = audited(race_file)
    after = audited(changed(race_file, where, -from_below, -from_above))
    if before.gap is None:
        assert after.verdict is Verdict.INCONSISTENT
    elif after.gap is not None:
        assert contains(before.gap, after.gap)


# Adding a measurement that the others already imply


def implied_measurements(race_file: RaceFile) -> list[tuple[str, dict[str, Any]]]:
    """Measurements that hold in every scenario of the race, each with the list it belongs in."""
    implied: list[tuple[str, dict[str, Any]]] = []
    for one in race_file["observations"]:
        implied.append(("observations", {**one, "id": "copy"}))
        implied.append(("observations", {**one, "id": "looser", "error": one["error"] + 1}))
    for one in race_file["sync"]:
        lo, hi = one["range"]
        implied.append(("sync", {**one, "id": "copy"}))
        implied.append(("sync", {**one, "id": "looser", "range": [lo - 1, hi + 2]}))
        implied.append(("sync", {"id": "reverse", "from": one["to"], "to": one["from"], "range": [-hi, -lo]}))
    for source in race_file["clocks"]:
        for target in race_file["clocks"]:
            if source["id"] != target["id"]:
                # C(to) - C(from) can be no smaller and no larger than the corrections themselves allow.
                lo = target["correction"][0] - source["correction"][1]
                hi = target["correction"][1] - source["correction"][0]
                spread = {"id": "spread", "from": source["id"], "to": target["id"], "range": [lo, hi]}
                implied.append(("sync", spread))
    return implied


@REPRODUCIBLE
@given(race_files(), st.data())
def test_adding_a_measurement_that_is_already_implied_changes_nothing(
    race_file: RaceFile, data: st.DataObject
) -> None:
    name, measurement = data.draw(st.sampled_from(implied_measurements(race_file)))
    position = data.draw(st.integers(0, len(race_file[name])))
    items = list(race_file[name])
    items.insert(position, measurement)
    assert answer(audited({**race_file, name: items})) == answer(audited(race_file))


# Scaling every number


def scaled(race_file: RaceFile, factor: int) -> RaceFile:
    def times(pair: list[int]) -> list[int]:
        return [factor * pair[0], factor * pair[1]]

    return with_lists(
        race_file,
        clocks=[{**one, "correction": times(one["correction"])} for one in race_file["clocks"]],
        observations=[
            {**one, "reading": factor * one["reading"], "error": factor * one["error"]}
            for one in race_file["observations"]
        ],
        sync=[{**one, "range": times(one["range"])} for one in race_file["sync"]],
    )


@pytest.mark.parametrize("factor", [2, 3, 7])
@REPRODUCIBLE
@given(race_files())
def test_multiplying_every_number_by_a_factor_multiplies_the_gap_by_it(
    factor: int, race_file: RaceFile
) -> None:
    before = audited(race_file)
    after = audited(scaled(race_file, factor))
    assert after.verdict is before.verdict
    assert after.possible == before.possible
    if before.gap is None:
        assert after.gap is None
    else:
        assert after.gap == Interval(factor * before.gap.lo, factor * before.gap.hi)
    lead = before.recorded_lead
    assert after.recorded_lead == (None if lead is None else factor * lead)
