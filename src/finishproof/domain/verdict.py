"""The verdict that follows from the bounds of the gap, and the outcomes that it leaves possible.

A gap of +1 or -1 is a win and 0 is a tie, so the sign of each bound is all that matters: a lower bound of 1
proves A, and a lower bound of 0 does not.
"""

from __future__ import annotations

from enum import Enum

from finishproof.domain.model import Verdict


class Outcome(Enum):
    """How a scenario ends: A first, a tie, or B first."""

    A = "A"
    TIE = "TIE"
    B = "B"


_POSSIBLE_OUTCOMES: dict[Verdict, tuple[Outcome, ...]] = {
    Verdict.A_PROVEN: (Outcome.A,),
    Verdict.B_PROVEN: (Outcome.B,),
    Verdict.TIE_PROVEN: (Outcome.TIE,),
    Verdict.A_OR_TIE: (Outcome.A, Outcome.TIE),
    Verdict.B_OR_TIE: (Outcome.TIE, Outcome.B),
    Verdict.UNDECIDED: (Outcome.A, Outcome.TIE, Outcome.B),
    Verdict.INCONSISTENT: (),
}


def classify(lower: int, upper: int) -> Verdict:
    """The verdict of a consistent race whose gap ranges from `lower` to `upper`.

    INCONSISTENT never comes from here: a race without scenarios has no bounds.
    """
    if lower > upper:
        # With lower 1 and upper -1 the rows for A and for B would both apply.
        raise ValueError("the lower bound of the gap exceeds the upper bound")
    if lower > 0:
        return Verdict.A_PROVEN
    if upper < 0:
        return Verdict.B_PROVEN
    if lower == upper == 0:
        return Verdict.TIE_PROVEN
    if lower == 0:
        return Verdict.A_OR_TIE
    if upper == 0:
        return Verdict.B_OR_TIE
    return Verdict.UNDECIDED


def possible_outcomes(verdict: Verdict) -> tuple[Outcome, ...]:
    """The outcomes that some scenario reaches, in the order A, TIE, B."""
    return _POSSIBLE_OUTCOMES[verdict]
