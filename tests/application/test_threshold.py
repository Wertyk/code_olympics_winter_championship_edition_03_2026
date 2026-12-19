"""The use case threshold: the answer of SPEC.md section 7 with certificates that the verifier accepts.

Every certificate of an answer is checked against the original race with the range of the sync replaced, as
`verify --assume` checks it. A finder that changes the answer of the real one stands in for a broken
search: whatever it gets wrong, the use case raises an internal error and returns no answer.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal

import pytest

from finishproof.application.assumption import Assumption
from finishproof.application.audit import InternalError
from finishproof.application.threshold import ThresholdReport, threshold
from finishproof.application.verify import verify as verify_use_case
from finishproof.domain.certificate import ConflictCertificate, ProvenCertificate
from finishproof.domain.model import Interval, Query, Race, UnknownSyncError, Verdict
from finishproof.domain.solver import Solution, solve
from finishproof.domain.threshold import LARGEST_K, Threshold, ThresholdResult, find_threshold
from finishproof.domain.verifier import Reason, verify

from ..domain.races import (
    LIMIT,
    clock,
    extreme_race,
    late_right_clock,
    limit_race,
    photo_finish,
    photo_finish_with_b_at_10001,
    photo_finish_with_second_sync,
    shared_clock,
)
from ..evidence import assert_evidence, broken_measurements, closed_weight, gap_of

ALWAYS = ThresholdResult.ALWAYS
AT_MOST = ThresholdResult.AT_MOST
NEVER = ThresholdResult.NEVER
INCONSISTENT = ThresholdResult.INCONSISTENT

Finder = Callable[[Race, str], Threshold]


Summary = tuple[ThresholdResult, str | None, int | None, int | None, int]


def summary(report: ThresholdReport) -> Summary:
    return report.result, report.winner, report.k, report.smallest_consistent_k, report.certificate_k


# Races with every result, and the expected summary derived by hand in tests/domain/races.py and
# tests/domain/test_threshold.py.
CASES: list[tuple[str, Race, Summary]] = [
    ("photo finish", photo_finish(), (AT_MOST, "A", 2, 0, 2)),
    ("b at 10001", photo_finish_with_b_at_10001(), (NEVER, None, None, 0, 0)),
    ("shared clock", shared_clock(), (ALWAYS, "A", None, 0, LARGEST_K)),
    ("late right clock", late_right_clock(), (AT_MOST, "A", 4, 3, 4)),
    ("swapped", replace(photo_finish(), query=Query("B", "A")), (AT_MOST, "A", 2, 0, 2)),
    (
        "extreme",
        extreme_race(),
        (AT_MOST, "B", 1_999_999_999_999, 1_999_999_999_998, 1_999_999_999_999),
    ),
    (
        "inconsistent",
        photo_finish_with_second_sync("left", "right", 10, 12),
        (INCONSISTENT, None, None, None, LARGEST_K),
    ),
    ("always from 7", shared_clock(correction=(0, 0), spare=(7, 9)), (ALWAYS, "A", None, 7, LARGEST_K)),
    (
        "never from 7",
        shared_clock(correction=(0, 0), spare=(7, 9), reading_of_b=10001),
        (NEVER, None, None, 7, 7),
    ),
    (
        "consistent only at K",
        replace(extreme_race(), clocks=(clock("left", -LIMIT, -LIMIT), clock("right", LIMIT, LIMIT))),
        (NEVER, None, None, LARGEST_K, LARGEST_K),
    ),
]
ANSWERED = [pytest.param(race_, expected, id=name) for name, race_, expected in CASES]
AT_MOST_ANSWERED = [
    pytest.param(race_, expected, id=name) for name, race_, expected in CASES if expected[0] is AT_MOST
]


@pytest.mark.parametrize(("race_", "expected"), ANSWERED)
def test_the_report_gives_the_answer_of_section_7_for_the_sync(race_: Race, expected: Summary) -> None:
    report = threshold(race_, "s1")
    assert report.sync == "s1"
    assert summary(report) == expected


@pytest.mark.parametrize(("race_", "expected"), ANSWERED)
def test_every_certificate_of_the_answer_is_accepted_for_the_original_race_with_the_sync_limited(
    race_: Race, expected: Summary
) -> None:
    report = threshold(race_, "s1")
    at_certificate = race_.with_sync_limit("s1", report.certificate_k)
    assert verify(at_certificate, report.certificate) is None
    assert verify_use_case(race_, report.certificate, Assumption("s1", report.certificate_k)).verified
    assert_evidence(at_certificate, report.certificate)
    smallest = report.smallest_consistent_k
    if smallest is None or smallest == 0:
        assert report.conflict_below is None
    else:
        assert report.conflict_below is not None
        below = race_.with_sync_limit("s1", smallest - 1)
        assert verify(below, report.conflict_below) is None
        assert verify_use_case(race_, report.conflict_below, Assumption("s1", smallest - 1)).verified
        closed_weight(below, report.conflict_below.conflict)


@pytest.mark.parametrize(("race_", "expected"), ANSWERED)
def test_the_certificate_proves_the_winner_or_that_there_is_none(race_: Race, expected: Summary) -> None:
    report = threshold(race_, "s1")
    certificate = report.certificate
    if report.result is INCONSISTENT:
        assert isinstance(certificate, ConflictCertificate)
    elif report.winner is None:
        assert isinstance(certificate, ProvenCertificate)
        assert certificate.verdict not in (Verdict.A_PROVEN, Verdict.B_PROVEN)
    else:
        proven = Verdict.A_PROVEN if report.winner == race_.query.first else Verdict.B_PROVEN
        assert certificate.verdict is proven


@pytest.mark.parametrize(("race_", "expected"), AT_MOST_ANSWERED)
def test_the_counterexample_is_a_scenario_at_k_plus_1_in_which_the_winner_does_not_win(
    race_: Race, expected: Summary
) -> None:
    report = threshold(race_, "s1")
    assert report.k is not None
    counterexample = report.counterexample
    assert counterexample is not None
    assert counterexample.k == report.k + 1
    after = race_.with_sync_limit("s1", counterexample.k)
    assert broken_measurements(after, counterexample.scenario) == []
    gap = gap_of(after, counterexample.scenario)
    assert counterexample.gap == gap
    assert (gap <= 0) if report.winner == race_.query.first else (gap >= 0)


def test_the_photo_finish_reports_a_proven_by_the_certificate_of_k_2_and_a_tie_at_k_3() -> None:
    report = threshold(photo_finish(), "s1")
    assert isinstance(report.certificate, ProvenCertificate)
    assert (report.certificate.verdict, report.certificate.gap) == (Verdict.A_PROVEN, Interval(1, 9))
    assert report.counterexample is not None
    assert (report.counterexample.k, report.counterexample.gap) == (3, 0)


@pytest.mark.parametrize("sync_id", ["s2", "left"])
def test_a_sync_that_the_race_does_not_have_is_an_unknown_sync(sync_id: str) -> None:
    with pytest.raises(UnknownSyncError) as raised:
        threshold(photo_finish(), sync_id)
    assert raised.value.sync_id == sync_id


def test_wrong_arguments_of_threshold_raise_type_errors() -> None:
    with pytest.raises(TypeError):
        threshold(None, "s1")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        threshold(photo_finish(), None)  # type: ignore[arg-type]


# The use case checks the answer


def broken(change: Callable[[Race, str, Threshold], Threshold]) -> Finder:
    """A finder that answers like the real one and then changes the answer."""

    def find_wrongly(race_: Race, sync_id: str) -> Threshold:
        return change(race_, sync_id, find_threshold(race_, sync_id))

    return find_wrongly


def internal_error(race_: Race, finder: Finder) -> InternalError:
    with pytest.raises(InternalError) as raised:
        threshold(race_, "s1", finder=finder)
    return raised.value


def solved_at(race_: Race, k: int) -> Solution:
    outcome = solve(race_.with_sync_limit("s1", k))
    assert isinstance(outcome, Solution)
    return outcome


def with_wrong_k(field: str, value: object) -> Finder:
    def changed(_: Race, __: str, real: Threshold) -> Threshold:
        if field == "counterexample":
            assert real.counterexample is not None
            return replace(real, counterexample=replace(real.counterexample, k=value))
        return replace(real, **{field: value})

    return broken(changed)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("k", Decimal(4)),
        ("evidence_k", Decimal(4)),
        ("smallest_consistent_k", Decimal(3)),
        ("smallest_consistent_k", 3.5),
        ("smallest_consistent_k", False),
        ("counterexample", Decimal(5)),
    ],
)
def test_every_k_returned_by_the_finder_must_be_a_plain_integer(field: str, value: object) -> None:
    error = internal_error(late_right_clock(), with_wrong_k(field, value))
    assert isinstance(error.__cause__, TypeError)


@pytest.mark.parametrize("field", ["k", "evidence_k", "smallest_consistent_k", "counterexample"])
@pytest.mark.parametrize("value", [-1, LARGEST_K + 1, pytest.param(10**5000, id="5001 digits")])
def test_every_k_out_of_range_in_the_answer_is_an_internal_error(field: str, value: int) -> None:
    error = internal_error(late_right_clock(), with_wrong_k(field, value))
    assert isinstance(error.__cause__, ValueError)


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda real: replace(real, evidence=replace(real.evidence, upper=True)), id="bound"),
        pytest.param(lambda real: replace(real, result="AT_MOST"), id="result"),
        pytest.param(lambda real: replace(real, winner=1), id="winner"),
        pytest.param(lambda real: replace(real, evidence_race=None), id="race"),
        pytest.param(lambda real: replace(real, counterexample={}), id="counterexample"),
        pytest.param(
            lambda real: replace(real, counterexample=replace(real.counterexample, gap=False)),
            id="counterexample gap",
        ),
        pytest.param(lambda real: replace(real, smallest_consistent_scenario={}), id="first scenario"),
        pytest.param(
            lambda real: replace(real, counterexample=replace(real.counterexample, scenario={})),
            id="counterexample scenario",
        ),
        pytest.param(
            lambda real: replace(real, conflict_below=replace(real.conflict_below, chain=(None,))),
            id="conflict step",
        ),
        pytest.param(lambda real: None, id="missing answer"),
    ],
)
def test_ill_typed_finder_evidence_is_an_internal_error(change: Callable[[Threshold], Threshold]) -> None:
    error = internal_error(late_right_clock(), broken(lambda _, __, real: change(real)))
    assert isinstance(error.__cause__, TypeError)


def test_a_smallest_consistent_k_one_too_high_is_noticed_by_its_conflict() -> None:
    # At k = 3 the conflict of k = 2 adds up to 0, so it proves nothing.
    too_high = broken(lambda _, __, real: replace(real, smallest_consistent_k=4))
    found = internal_error(late_right_clock(), too_high)
    assert found.rejection is not None
    assert found.rejection.reason is Reason.R_CYCLE_WEIGHT


def test_a_smallest_consistent_k_one_too_low_is_noticed_by_its_scenario() -> None:
    # The conflict of k = 2 holds at k = 1 as well, but no scenario of k = 3 satisfies the race at k = 2.
    too_low = broken(lambda _, __, real: replace(real, smallest_consistent_k=2))
    found = internal_error(late_right_clock(), too_low)
    assert found.rejection is not None
    assert found.rejection.reason is Reason.R_SCENARIO_VIOLATION


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda real: replace(real, smallest_consistent_k=1), id="positive without a conflict"),
        pytest.param(lambda real: replace(real, smallest_consistent_k=-1), id="negative"),
        pytest.param(lambda real: replace(real, smallest_consistent_k=None), id="missing"),
        pytest.param(lambda real: replace(real, smallest_consistent_scenario=None), id="scenario missing"),
    ],
)
def test_a_false_smallest_consistent_k_of_the_photo_finish_is_noticed(
    change: Callable[[Threshold], Threshold],
) -> None:
    internal_error(photo_finish(), broken(lambda _, __, real: change(real)))


def test_a_threshold_one_too_high_is_noticed_by_its_certificate() -> None:
    def one_more(_: Race, __: str, real: Threshold) -> Threshold:
        return replace(real, k=3, evidence_k=3)

    found = internal_error(photo_finish(), broken(one_more))
    assert found.rejection is not None
    assert found.rejection.reason is Reason.R_CHAIN_WEIGHT


def test_a_threshold_one_too_low_with_true_evidence_is_noticed_by_its_counterexample() -> None:
    def one_less(race_: Race, _: str, real: Threshold) -> Threshold:
        assert real.counterexample is not None
        evidence = solved_at(race_, 1)
        moved = replace(real.counterexample, k=2)
        return replace(
            real,
            k=1,
            evidence_k=1,
            evidence_race=race_.with_sync_limit("s1", 1),
            evidence=evidence,
            counterexample=moved,
        )

    found = internal_error(photo_finish(), broken(one_less))
    assert found.rejection is not None
    assert found.rejection.reason is Reason.R_SCENARIO_VIOLATION


def test_a_counterexample_at_another_k_than_the_next_one_is_noticed() -> None:
    def elsewhere(_: Race, __: str, real: Threshold) -> Threshold:
        assert real.counterexample is not None
        return replace(real, counterexample=replace(real.counterexample, k=4))

    internal_error(photo_finish(), broken(elsewhere))


def test_a_counterexample_in_which_the_winner_wins_is_noticed() -> None:
    def winning(race_: Race, _: str, real: Threshold) -> Threshold:
        # The lower scenario of k = 2 has gap 1 and is a scenario at k = 3 too.
        scenario = solved_at(race_, 2).lower_scenario
        assert real.counterexample is not None
        return replace(real, counterexample=replace(real.counterexample, gap=1, scenario=scenario))

    found = internal_error(photo_finish(), broken(winning))
    assert found.rejection is None


def test_a_counterexample_that_claims_another_gap_than_its_own_is_noticed() -> None:
    def misstated(_: Race, __: str, real: Threshold) -> Threshold:
        # The counterexample of k = 3 has gap 0.
        assert real.counterexample is not None
        return replace(real, counterexample=replace(real.counterexample, gap=-1))

    internal_error(photo_finish(), broken(misstated))


def test_always_with_evidence_that_proves_no_winner_is_noticed() -> None:
    def always(race_: Race, _: str, real: Threshold) -> Threshold:
        widest = race_.with_sync_limit("s1", LARGEST_K)
        # Section 6.1: without s1 the gap is [-1, 11].
        return replace(
            real,
            result=ALWAYS,
            k=None,
            evidence_k=LARGEST_K,
            evidence_race=widest,
            evidence=solve(widest),
            counterexample=None,
        )

    found = internal_error(photo_finish(), broken(always))
    assert found.rejection is None


def test_never_with_evidence_that_proves_a_winner_is_noticed() -> None:
    def never(race_: Race, _: str, real: Threshold) -> Threshold:
        return replace(
            real,
            result=NEVER,
            winner=None,
            k=None,
            evidence_k=0,
            evidence_race=race_.with_sync_limit("s1", 0),
            evidence=solved_at(race_, 0),
            counterexample=None,
        )

    internal_error(photo_finish(), broken(never))


def test_a_winner_other_than_the_one_that_the_certificate_proves_is_noticed() -> None:
    internal_error(photo_finish(), broken(lambda _, __, real: replace(real, winner="B")))


def test_an_answer_that_leaves_out_a_part_of_its_result_is_noticed() -> None:
    internal_error(photo_finish(), broken(lambda _, __, real: replace(real, counterexample=None)))


def test_an_inconsistent_result_for_a_consistent_race_is_noticed() -> None:
    def inconsistent(race_: Race, _: str, real: Threshold) -> Threshold:
        widest = race_.with_sync_limit("s1", LARGEST_K)
        return replace(
            real,
            result=INCONSISTENT,
            winner=None,
            k=None,
            smallest_consistent_k=None,
            evidence_k=LARGEST_K,
            evidence_race=widest,
            evidence=solve(widest),
            counterexample=None,
            smallest_consistent_scenario=None,
        )

    internal_error(photo_finish(), broken(inconsistent))


def test_evidence_with_bounds_that_cross_is_an_internal_error() -> None:
    def crossed(_: Race, __: str, real: Threshold) -> Threshold:
        assert isinstance(real.evidence, Solution)
        return replace(real, evidence=replace(real.evidence, lower=20))

    found = internal_error(photo_finish(), broken(crossed))
    assert found.rejection is None


# The time budget of section 3.1


def threshold_limit_race() -> Race:
    """The consistent race at the limits of tests/domain/races.py with B read 1500000000 later.

    With u(i) = C(ci) - LIMIT_CORRECTIONS[i], the flashes keep u(30) - u(0) within [-60, 60], and t30 at
    [-k, k] keeps u(31) - u(30) within [7777777 - k, 7777777 + k]; every other path is looser by about
    LIMIT. So gap = 1500000003 + u(31) - u(0) + (error of b - error of a) has the lower bound
    1500000003 + 7777777 - k - 60 - 12 = 1507777708 - k. Already k = 0 is consistent, and A is proven up to
    k = 1507777707.
    """
    base = limit_race(contradiction=False)
    observations = tuple(
        replace(seen, reading=seen.reading + 1_500_000_000) if seen.id == "b" else seen
        for seen in base.observations
    )
    return replace(base, observations=observations)


def test_a_race_at_the_limits_with_a_threshold_above_1_000_000_000_is_answered_within_10_seconds() -> None:
    race_ = threshold_limit_race()
    started = time.perf_counter()
    report = threshold(race_, "t30")
    assert time.perf_counter() - started < 10
    assert summary(report) == (AT_MOST, "A", 1_507_777_707, 0, 1_507_777_707)
    assert report.counterexample is not None
    assert (report.counterexample.k, report.counterexample.gap) == (1_507_777_708, 0)
