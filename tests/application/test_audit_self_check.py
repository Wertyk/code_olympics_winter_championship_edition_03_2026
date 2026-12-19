"""The audit verifies its own certificate, and an assumption changes the race that it audits.

A broken solver is passed in where the audit expects the solver. Whatever it gets wrong, the audit raises an
internal error and returns no verdict (SPEC.md section 5.4).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest

from finishproof.application.assumption import Assumption
from finishproof.application.audit import InternalError, audit
from finishproof.domain.model import Interval, Race, UnknownSyncError, Verdict
from finishproof.domain.solver import Conflict, Solution, solve
from finishproof.domain.verifier import Reason

from ..domain.races import photo_finish

Solver = Callable[[Race], Solution | Conflict]


def broken(change: Callable[[Solution], Solution | Conflict]) -> Solver:
    """A solver that answers like the real one and then changes the answer."""

    def solve_wrongly(race_: Race) -> Solution | Conflict:
        solution = solve(race_)
        assert isinstance(solution, Solution)
        return change(solution)

    return solve_wrongly


def rejection_of(race_: Race, solver: Solver) -> Reason:
    with pytest.raises(InternalError) as raised:
        audit(race_, solver=solver)
    assert raised.value.rejection is not None
    return raised.value.rejection.reason


def test_a_solver_that_claims_lower_bound_1_for_the_race_with_range_3_makes_the_audit_raise() -> None:
    # The true gap is [0, 10]: the chain proves only gap >= 0, so 1 would turn A_OR_TIE into A_PROVEN.
    claims_a = broken(lambda solution: replace(solution, lower=1))
    assert rejection_of(photo_finish(-3, 3), claims_a) is Reason.R_CHAIN_WEIGHT


def test_a_solver_that_returns_an_empty_conflict_for_a_consistent_race_makes_the_audit_raise() -> None:
    reason = rejection_of(photo_finish(-2, 2), lambda race_: Conflict(()))
    assert reason is Reason.R_OPEN_CYCLE


def test_a_solver_that_returns_a_closed_chain_of_positive_weight_as_conflict_makes_the_audit_raise() -> None:
    def joined(solution: Solution) -> Conflict:
        return Conflict(solution.lower_chain + solution.upper_chain)

    assert rejection_of(photo_finish(-2, 2), broken(joined)) is Reason.R_CYCLE_WEIGHT


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        pytest.param(lambda one: replace(one, upper=one.upper + 1), Reason.R_CHAIN_WEIGHT, id="upper bound"),
        pytest.param(
            lambda one: replace(one, lower_chain=one.upper_chain), Reason.R_BROKEN_CHAIN, id="lower chain"
        ),
        pytest.param(lambda one: replace(one, upper_chain=()), Reason.R_BROKEN_CHAIN, id="empty upper chain"),
        pytest.param(
            lambda one: replace(one, lower_scenario=one.upper_scenario), Reason.R_SCENARIO_GAP, id="scenario"
        ),
        pytest.param(lambda one: replace(one, tie_scenario=None), Reason.R_TIE, id="tie scenario left out"),
    ],
)
def test_a_solver_with_a_wrong_bound_chain_or_scenario_makes_the_audit_raise(
    change: Callable[[Solution], Solution], reason: Reason
) -> None:
    assert rejection_of(photo_finish(-3, 3), broken(change)) is reason


def test_a_solver_that_answers_for_another_race_makes_the_audit_raise() -> None:
    # The proof for the range [-2, 2] names the same steps, but s1 weighs 4 in the race that is audited.
    reason = rejection_of(photo_finish(-4, 4), lambda race_: solve(photo_finish(-2, 2)))
    assert reason is Reason.R_CHAIN_WEIGHT


def test_a_solver_whose_lower_bound_exceeds_its_upper_bound_makes_the_audit_raise() -> None:
    # No verdict follows from such bounds, so no certificate can be written for the verifier.
    with pytest.raises(InternalError) as raised:
        audit(photo_finish(-2, 2), solver=broken(lambda solution: replace(solution, lower=10, upper=9)))
    assert raised.value.rejection is None


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda one: replace(one, lower=True), id="boolean bound"),
        pytest.param(lambda one: replace(one, lower_chain=("o2",)), id="wrong step"),
        pytest.param(lambda one: replace(one, upper_scenario=None), id="missing upper scenario"),
        pytest.param(lambda one: Conflict((None,)), id="wrong conflict step"),
        pytest.param(lambda one: None, id="missing outcome"),
    ],
)
def test_ill_typed_solver_evidence_is_an_internal_error(
    change: Callable[[Solution], Solution | Conflict],
) -> None:
    with pytest.raises(InternalError) as raised:
        audit(photo_finish(-2, 2), solver=broken(change))
    assert isinstance(raised.value.__cause__, TypeError)


def test_wrong_arguments_of_the_audit_raise_type_errors() -> None:
    with pytest.raises(TypeError):
        audit(None)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        audit(photo_finish(), ("s1", 2))  # type: ignore[arg-type]


def test_the_audit_with_the_real_solver_passed_in_gives_the_same_report_as_without() -> None:
    assert audit(photo_finish(-3, 3), solver=solve) == audit(photo_finish(-3, 3))


def test_an_internal_error_names_the_reason_and_the_detail_of_the_rejection() -> None:
    with pytest.raises(InternalError) as raised:
        audit(photo_finish(-3, 3), solver=broken(lambda solution: replace(solution, lower=1)))
    message = str(raised.value)
    assert raised.value.rejection is not None
    assert "R_CHAIN_WEIGHT" in message
    assert raised.value.rejection.detail in message


# Assumptions


@pytest.mark.parametrize(
    ("k", "verdict", "gap"),
    [
        pytest.param(4, Verdict.UNDECIDED, Interval(-1, 11), id="k=4"),
        pytest.param(3, Verdict.A_OR_TIE, Interval(0, 10), id="k=3"),
        pytest.param(2, Verdict.A_PROVEN, Interval(1, 9), id="k=2"),
        pytest.param(1, Verdict.A_PROVEN, Interval(2, 8), id="k=1"),
        pytest.param(0, Verdict.A_PROVEN, Interval(3, 7), id="k=0"),
    ],
)
def test_assuming_k_for_the_sync_of_section_6_1_gives_the_row_of_its_table_whatever_the_range_in_the_file(
    k: int, verdict: Verdict, gap: Interval
) -> None:
    for file_range in ((-4, 4), (10, 12), (-1000, 1000)):
        report = audit(photo_finish(*file_range), Assumption("s1", k))
        assert (report.verdict, report.gap) == (verdict, gap)
        assert report.assumption == Assumption("s1", k)
        assert report.recorded_lead == 5


def test_an_audit_without_an_assumption_reports_none() -> None:
    assert audit(photo_finish(-2, 2)).assumption is None


def test_an_audit_assuming_a_sync_that_the_race_does_not_have_is_an_unknown_sync() -> None:
    with pytest.raises(UnknownSyncError):
        audit(photo_finish(-2, 2), Assumption("s2", 2))
