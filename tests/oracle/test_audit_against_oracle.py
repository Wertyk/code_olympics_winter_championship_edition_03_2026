"""The audit and the oracle give the same answers for thousands of small races, and the evidence holds.

The oracle visits every integer scenario and collects the outcomes from their gaps. The audit follows shortest
paths and derives the outcomes from the bounds through the table of SPEC.md section 4. A race without any
scenario is inconsistent, and the bounds are the smallest and the largest gap of a scenario (section 2).
The chains, conflicts and scenarios of every certificate are checked with tests/evidence.py, which follows
section 5.1 and section 2 and does not use the solver.

The variety of the races is counted in the same run that compares them, by the verdict that the outcomes seen
by the oracle give, so that it describes the races that were compared.
"""

from __future__ import annotations

from collections import Counter

from hypothesis import given, settings

from finishproof.application.audit import audit
from finishproof.domain.model import Verdict

from ..evidence import assert_evidence
from ..strategies import RaceFile, race_files, race_from_file
from .brute_force import enumerate_race

# Some draws repeat an earlier race, so more are drawn than the number of distinct races required.
DRAWN = 2500
DISTINCT = 2000
COMPARISON = settings(derandomize=True, database=None, deadline=None, max_examples=DRAWN)

# Section 4: the verdict for each set of possible outcomes. Every integer between the bounds is a gap, so A
# and B are never possible without a tie.
VERDICT_OF_OUTCOMES = {
    frozenset(): Verdict.INCONSISTENT,
    frozenset({"A"}): Verdict.A_PROVEN,
    frozenset({"B"}): Verdict.B_PROVEN,
    frozenset({"TIE"}): Verdict.TIE_PROVEN,
    frozenset({"A", "TIE"}): Verdict.A_OR_TIE,
    frozenset({"TIE", "B"}): Verdict.B_OR_TIE,
    frozenset({"A", "TIE", "B"}): Verdict.UNDECIDED,
}


def compared(race_file: RaceFile) -> Verdict:
    """Check the audit of the race against the oracle and its evidence against the race; return the verdict
    that the outcomes seen by the oracle give."""
    answer = enumerate_race(race_file)
    race_ = race_from_file(race_file)
    report = audit(race_)
    verdict = VERDICT_OF_OUTCOMES[answer.outcomes]
    assert report.verdict is verdict
    assert (report.verdict is not Verdict.INCONSISTENT) is answer.consistent
    gap = None if report.gap is None else (report.gap.lo, report.gap.hi)
    assert gap == ((answer.lower, answer.upper) if answer.consistent else None)
    assert {outcome.value for outcome in report.possible} == answer.outcomes
    assert_evidence(race_, report.certificate)
    return verdict


def test_audit_and_oracle_agree_and_the_evidence_holds_on_2000_distinct_races_with_every_verdict() -> None:
    verdict_of_race: dict[str, Verdict] = {}

    @COMPARISON
    @given(race_files())
    def compare(race_file: RaceFile) -> None:
        verdict_of_race[repr(race_file)] = compared(race_file)

    compare()
    distinct = len(verdict_of_race)
    assert distinct >= DISTINCT
    verdicts = Counter(verdict_of_race.values())
    # Every verdict in at least 5 percent of the distinct races.
    rare = {verdict.value: verdicts[verdict] for verdict in Verdict if verdicts[verdict] * 20 < distinct}
    assert rare == {}
