"""The audit of a race: verdict, gap, possible outcomes, recorded lead, and the evidence behind them.

Expected answers come from SPEC.md sections 4 and 6. The photo finish of section 6.1 moves the lower bound
through 1, 0 and -1 as its sync range grows from 2 to 4, and with the query swapped it moves the upper bound
through -1, 0 and 1, so every bound at which the verdict changes is tested on both sides.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from typing import Any

import pytest
from hypothesis import given, settings

from finishproof.application.audit import AuditReport, audit
from finishproof.domain.certificate import ConflictCertificate, ProvenCertificate
from finishproof.domain.model import Interval, Race, Verdict
from finishproof.domain.verdict import Outcome

from ..domain.races import clock, observation, photo_finish, race
from ..evidence import assert_evidence
from ..strategies import RaceFile, race_files, race_from_file

A, TIE, B = Outcome.A, Outcome.TIE, Outcome.B

REPRODUCIBLE = settings(derandomize=True, database=None, deadline=None, max_examples=500)


def swapped(race_: Race) -> Race:
    return race(race_.clocks, race_.observations, race_.syncs, query=("B", "A"))


def one_clock(readings_a: list[int], readings_b: list[int], lo: int, hi: int, error: int) -> Race:
    """A race of one clock that read A and B at the given times, every reading with the same error."""
    seen = [observation(f"a{index}", "A", "c", reading, error) for index, reading in enumerate(readings_a)]
    seen += [observation(f"b{index}", "B", "c", reading, error) for index, reading in enumerate(readings_b)]
    return race([clock("c", lo, hi)], seen)


def shared_flash(flash_on_right: int) -> Race:
    """Section 6.4: no sync, and a flash F seen by both clocks."""
    return race(
        [clock("left", -50, 50), clock("right", -50, 50)],
        [
            observation("o1", "A", "left", 10000, 1),
            observation("o2", "B", "right", 10005, 1),
            observation("f1", "F", "left", 5000, 0),
            observation("f2", "F", "right", flash_on_right, 0),
        ],
    )


def assert_report(report: AuditReport, verdict: Verdict, gap: tuple[int, int], *outcomes: Outcome) -> None:
    assert report.verdict is verdict
    assert report.gap == Interval(*gap)
    assert report.possible == outcomes
    assert isinstance(report.certificate, ProvenCertificate)
    assert report.certificate.verdict is verdict
    assert report.certificate.gap == Interval(*gap)


# One verdict each


def test_photo_finish_with_a_sync_of_2_proves_a_with_lower_bound_1() -> None:
    assert_report(audit(photo_finish(-2, 2)), Verdict.A_PROVEN, (1, 9), A)


def test_photo_finish_with_a_sync_of_2_and_the_query_swapped_proves_b_with_upper_bound_minus_1() -> None:
    assert_report(audit(swapped(photo_finish(-2, 2))), Verdict.B_PROVEN, (-9, -1), B)


def test_equal_readings_without_error_on_one_clock_prove_a_tie() -> None:
    assert_report(audit(one_clock([10000], [10000], -5, 5, 0)), Verdict.TIE_PROVEN, (0, 0), TIE)


def test_photo_finish_with_a_sync_of_3_is_a_or_tie_with_lower_bound_0() -> None:
    assert_report(audit(photo_finish(-3, 3)), Verdict.A_OR_TIE, (0, 10), A, TIE)


def test_photo_finish_with_a_sync_of_3_and_the_query_swapped_is_b_or_tie_with_upper_bound_0() -> None:
    assert_report(audit(swapped(photo_finish(-3, 3))), Verdict.B_OR_TIE, (-10, 0), TIE, B)


def test_photo_finish_with_a_sync_of_4_is_undecided_with_lower_bound_minus_1() -> None:
    assert_report(audit(photo_finish(-4, 4)), Verdict.UNDECIDED, (-1, 11), A, TIE, B)


def test_photo_finish_with_a_sync_of_4_and_the_query_swapped_is_undecided_with_upper_bound_1() -> None:
    assert_report(audit(swapped(photo_finish(-4, 4))), Verdict.UNDECIDED, (-11, 1), A, TIE, B)


def test_the_contradiction_of_section_6_5_is_inconsistent_without_gap_or_outcomes() -> None:
    report = audit(photo_finish(10, 12))
    assert report.verdict is Verdict.INCONSISTENT
    assert report.gap is None
    assert report.possible == ()
    assert isinstance(report.certificate, ConflictCertificate)
    assert report.certificate.verdict is Verdict.INCONSISTENT


# Every example of section 6


@pytest.mark.parametrize(
    ("race_", "gap", "verdict"),
    [
        pytest.param(photo_finish(-4, 4), (-1, 11), Verdict.UNDECIDED, id="6.1 k=4"),
        pytest.param(photo_finish(-3, 3), (0, 10), Verdict.A_OR_TIE, id="6.1 k=3"),
        pytest.param(photo_finish(-2, 2), (1, 9), Verdict.A_PROVEN, id="6.1 k=2"),
        pytest.param(photo_finish(-1, 1), (2, 8), Verdict.A_PROVEN, id="6.1 k=1"),
        pytest.param(photo_finish(0, 0), (3, 7), Verdict.A_PROVEN, id="6.1 k=0"),
        pytest.param(swapped(photo_finish(-3, 3)), (-10, 0), Verdict.B_OR_TIE, id="6.1 swapped k=3"),
        pytest.param(swapped(photo_finish(-2, 2)), (-9, -1), Verdict.B_PROVEN, id="6.1 swapped k=2"),
        pytest.param(one_clock([10000], [10005], -50, 50, 1), (3, 7), Verdict.A_PROVEN, id="6.2"),
        pytest.param(one_clock([10000], [10000], -5, 5, 0), (0, 0), Verdict.TIE_PROVEN, id="6.3"),
        pytest.param(shared_flash(5003), (0, 4), Verdict.A_OR_TIE, id="6.4 r=5003"),
        pytest.param(shared_flash(5002), (1, 5), Verdict.A_PROVEN, id="6.4 r=5002"),
        pytest.param(one_clock([10000], [10003], -3, 3, 1), (1, 5), Verdict.A_PROVEN, id="6.6 10000 only"),
        pytest.param(one_clock([10001], [10003], -3, 3, 1), (0, 4), Verdict.A_OR_TIE, id="6.6 10001 only"),
        pytest.param(one_clock([10000, 10001], [10003], -3, 3, 1), (1, 4), Verdict.A_PROVEN, id="6.6 both"),
    ],
)
def test_every_example_of_section_6_has_the_listed_gap_and_verdict(
    race_: Race, gap: tuple[int, int], verdict: Verdict
) -> None:
    report = audit(race_)
    assert (report.verdict, report.gap) == (verdict, Interval(*gap))


# The certificate


@pytest.mark.parametrize(
    "race_",
    [
        pytest.param(photo_finish(-4, 4), id="6.1 k=4"),
        pytest.param(photo_finish(-2, 2), id="6.1 k=2"),
        pytest.param(swapped(photo_finish(-3, 3)), id="6.1 swapped k=3"),
        pytest.param(photo_finish(10, 12), id="6.5"),
    ],
)
def test_the_report_carries_a_certificate_whose_evidence_holds_for_the_race(race_: Race) -> None:
    assert_evidence(race_, audit(race_).certificate)


def test_a_finished_report_cannot_be_changed_through_its_scenarios() -> None:
    report = audit(photo_finish(-3, 3))
    certificate = report.certificate
    assert isinstance(certificate, ProvenCertificate)
    assert certificate.scenarios.tie is not None
    for scenario in (certificate.scenarios.lower, certificate.scenarios.upper, certificate.scenarios.tie):
        times, corrections = dict(scenario.times), dict(scenario.corrections)
        with pytest.raises(TypeError):
            scenario.times["B"] = 0  # type: ignore[index]
        with pytest.raises(TypeError):
            scenario.corrections["left"] = 0  # type: ignore[index]
        assert (dict(scenario.times), dict(scenario.corrections)) == (times, corrections)
    assert report == audit(photo_finish(-3, 3))


def test_a_finished_report_cannot_be_given_another_certificate() -> None:
    report = audit(photo_finish(-2, 2))
    with pytest.raises(FrozenInstanceError):
        report.certificate = audit(photo_finish(-4, 4)).certificate  # type: ignore[misc]
    assert report.verdict is Verdict.A_PROVEN


# The recorded lead


@pytest.mark.parametrize("k", [4, 3, 2, 1, 0])
def test_the_recorded_lead_of_the_photo_finish_is_5_whatever_the_verdict(k: int) -> None:
    assert audit(photo_finish(-k, k)).recorded_lead == 5


def test_the_recorded_lead_is_the_reading_of_the_second_event_of_the_query_minus_that_of_the_first() -> None:
    assert audit(swapped(photo_finish(-2, 2))).recorded_lead == -5


@pytest.mark.parametrize(
    ("readings_a", "readings_b", "lead"),
    [
        pytest.param([10000], [10003], 3, id="A once at 10000"),
        pytest.param([10001], [10003], 2, id="A once at 10001"),
        pytest.param([10000, 10001], [10003], None, id="A twice"),
        pytest.param([10000], [10003, 10004], None, id="B twice"),
        pytest.param([10000, 10001], [10003, 10004], None, id="both twice"),
    ],
)
def test_the_recorded_lead_is_present_only_with_one_observation_of_each_event(
    readings_a: list[int], readings_b: list[int], lead: int | None
) -> None:
    assert audit(one_clock(readings_a, readings_b, -3, 3, 1)).recorded_lead == lead


def test_two_observations_of_an_event_outside_the_query_keep_the_recorded_lead() -> None:
    assert audit(shared_flash(5003)).recorded_lead == 5


def test_an_inconsistent_race_with_one_observation_of_each_event_keeps_its_recorded_lead() -> None:
    assert audit(photo_finish(10, 12)).recorded_lead == 5


def test_a_recorded_lead_for_b_does_not_stop_a_from_being_proven() -> None:
    # T = reading + correction with no error: T(A) = 10005 + 0 and T(B) = 10000 + 10, so the gap is exactly 5.
    late_clock = race(
        [clock("left", 0, 0), clock("right", 10, 10)],
        [observation("o1", "A", "left", 10005, 0), observation("o2", "B", "right", 10000, 0)],
    )
    report = audit(late_clock)
    assert report.recorded_lead == -5
    assert_report(report, Verdict.A_PROVEN, (5, 5), A)


def with_one_observation_of_each_queried_event(race_file: RaceFile) -> RaceFile:
    """The race without the second observation of A and of B, where there is one."""
    kept, queried = [], set()
    for one in race_file["observations"]:
        if one["event"] in race_file["query"]:
            if one["event"] in queried:
                continue
            queried.add(one["event"])
        kept.append(one)
    return {**race_file, "observations": kept}


def with_copy_of_the_observation_of(race_file: RaceFile, event: str) -> RaceFile:
    (copied,) = [one for one in race_file["observations"] if one["event"] == event]
    return {**race_file, "observations": [*race_file["observations"], {**copied, "id": "copy"}]}


def answer(report: AuditReport) -> tuple[Any, ...]:
    return report.verdict, report.gap, report.possible


@REPRODUCIBLE
@given(race_files())
def test_removing_the_recorded_lead_by_a_copied_observation_changes_no_verdict(race_file: RaceFile) -> None:
    single = with_one_observation_of_each_queried_event(race_file)
    before = audit(race_from_file(single))
    assert before.recorded_lead is not None
    for event in single["query"]:
        after = audit(race_from_file(with_copy_of_the_observation_of(single, event)))
        assert after.recorded_lead is None
        assert answer(after) == answer(before)
