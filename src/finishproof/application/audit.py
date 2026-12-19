"""The audit of a race: the verdict, the bounds of the gap, and the evidence behind them."""

from __future__ import annotations

from dataclasses import dataclass

from finishproof.domain.model import Interval, Race, Verdict
from finishproof.domain.solver import Conflict, Solution, solve
from finishproof.domain.verdict import Outcome, classify, possible_outcomes


@dataclass(frozen=True, slots=True)
class AuditReport:
    """`gap` runs from lower to upper and is None exactly when the race is inconsistent.

    `evidence` is the Solution with the chains and scenarios of a consistent race, or the Conflict of an
    inconsistent one. `recorded_lead` is the reading of the second event of the query minus the reading of the
    first, or None unless each of the two events has exactly one observation.
    """

    verdict: Verdict
    gap: Interval | None
    possible: tuple[Outcome, ...]
    recorded_lead: int | None
    evidence: Solution | Conflict


def audit(race: Race) -> AuditReport:
    evidence = solve(race)
    verdict = Verdict.INCONSISTENT
    gap: Interval | None = None
    if isinstance(evidence, Solution):
        verdict = classify(evidence.lower, evidence.upper)
        gap = Interval(evidence.lower, evidence.upper)
    return AuditReport(verdict, gap, possible_outcomes(verdict), _recorded_lead(race), evidence)


def _recorded_lead(race: Race) -> int | None:
    # What the scoreboard shows. It is computed apart from the solver so that it cannot sway the verdict.
    first = [one.reading for one in race.observations if one.event == race.query.first]
    second = [one.reading for one in race.observations if one.event == race.query.second]
    if len(first) != 1 or len(second) != 1:
        return None
    return second[0] - first[0]
