"""The verdict table of SPEC.md section 4.

A gap of +1 or -1 is a win and 0 is a tie, so the bounds -1, 0 and 1 are where one verdict turns into another.
Each of them is tested as the lower and as the upper bound.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from finishproof.domain.model import Verdict
from finishproof.domain.verdict import Outcome, classify, possible_outcomes

A, TIE, B = Outcome.A, Outcome.TIE, Outcome.B

REPRODUCIBLE = settings(derandomize=True, database=None, deadline=None, max_examples=300)


@pytest.mark.parametrize(("lower", "upper"), [(1, 1), (1, 9), (3, 7), (1, 2 * 10**12)])
def test_a_lower_bound_of_1_or_more_proves_a(lower: int, upper: int) -> None:
    assert classify(lower, upper) is Verdict.A_PROVEN


@pytest.mark.parametrize(("lower", "upper"), [(-1, -1), (-9, -1), (-7, -3), (-2 * 10**12, -1)])
def test_an_upper_bound_of_minus_1_or_less_proves_b(lower: int, upper: int) -> None:
    assert classify(lower, upper) is Verdict.B_PROVEN


def test_both_bounds_0_prove_a_tie() -> None:
    assert classify(0, 0) is Verdict.TIE_PROVEN


@pytest.mark.parametrize("upper", [1, 4, 10, 2 * 10**12])
def test_a_lower_bound_of_0_and_a_positive_upper_bound_is_a_or_tie(upper: int) -> None:
    assert classify(0, upper) is Verdict.A_OR_TIE


@pytest.mark.parametrize("lower", [-1, -4, -10, -2 * 10**12])
def test_a_negative_lower_bound_and_an_upper_bound_of_0_is_b_or_tie(lower: int) -> None:
    assert classify(lower, 0) is Verdict.B_OR_TIE


@pytest.mark.parametrize(("lower", "upper"), [(-1, 1), (-1, 11), (-11, 1), (-2 * 10**12, 2 * 10**12)])
def test_a_negative_lower_bound_and_a_positive_upper_bound_is_undecided(lower: int, upper: int) -> None:
    assert classify(lower, upper) is Verdict.UNDECIDED


@pytest.mark.parametrize(
    ("lower", "upper", "verdict"),
    [
        pytest.param(-1, -1, Verdict.B_PROVEN, id="lower -1, upper -1"),
        pytest.param(-1, 0, Verdict.B_OR_TIE, id="lower -1, upper 0"),
        pytest.param(-1, 1, Verdict.UNDECIDED, id="lower -1, upper 1"),
        pytest.param(0, 0, Verdict.TIE_PROVEN, id="lower 0, upper 0"),
        pytest.param(0, 1, Verdict.A_OR_TIE, id="lower 0, upper 1"),
        pytest.param(1, 1, Verdict.A_PROVEN, id="lower 1, upper 1"),
    ],
)
def test_every_pair_of_bounds_from_minus_1_to_1_has_the_verdict_of_the_table(
    lower: int, upper: int, verdict: Verdict
) -> None:
    assert classify(lower, upper) is verdict


@pytest.mark.parametrize(("lower", "upper"), [(1, 0), (0, -1), (1, -1), (5, 3)])
def test_a_lower_bound_above_the_upper_bound_is_refused(lower: int, upper: int) -> None:
    # No scenario has such a gap; with lower 1 and upper -1 both "A" and "B" would even look proven.
    with pytest.raises(ValueError):
        classify(lower, upper)


@REPRODUCIBLE
@given(st.integers(-(10**13), 10**13), st.integers(0, 10**13))
def test_bounds_always_give_one_of_the_six_verdicts_of_a_consistent_race(lower: int, width: int) -> None:
    verdict = classify(lower, lower + width)
    assert verdict is not Verdict.INCONSISTENT
    outcomes = possible_outcomes(verdict)
    assert (A in outcomes) is (lower + width > 0)
    assert (TIE in outcomes) is (lower <= 0 <= lower + width)
    assert (B in outcomes) is (lower < 0)


@pytest.mark.parametrize(
    ("verdict", "outcomes"),
    [
        pytest.param(Verdict.A_PROVEN, (A,), id="A_PROVEN"),
        pytest.param(Verdict.B_PROVEN, (B,), id="B_PROVEN"),
        pytest.param(Verdict.TIE_PROVEN, (TIE,), id="TIE_PROVEN"),
        pytest.param(Verdict.A_OR_TIE, (A, TIE), id="A_OR_TIE"),
        pytest.param(Verdict.B_OR_TIE, (TIE, B), id="B_OR_TIE"),
        pytest.param(Verdict.UNDECIDED, (A, TIE, B), id="UNDECIDED"),
        pytest.param(Verdict.INCONSISTENT, (), id="INCONSISTENT"),
    ],
)
def test_possible_outcomes_follow_the_table_in_the_order_a_tie_b(
    verdict: Verdict, outcomes: tuple[Outcome, ...]
) -> None:
    assert possible_outcomes(verdict) == outcomes


def test_outcomes_carry_the_words_of_the_json_output() -> None:
    assert [outcome.value for outcome in Outcome] == ["A", "TIE", "B"]
