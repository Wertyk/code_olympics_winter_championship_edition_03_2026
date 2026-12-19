"""The audit and the oracle give the same answers for thousands of small races.

The oracle visits every integer scenario and collects the outcomes from their gaps. The audit follows shortest
paths and derives the outcomes from the bounds through the table of SPEC.md section 4. A race without any
scenario is inconsistent, and the bounds are the smallest and the largest gap of a scenario (section 2).
"""

from __future__ import annotations

from collections import Counter

from hypothesis import given, settings

from finishproof.application.audit import audit
from finishproof.domain.model import Verdict

from ..strategies import RaceFile, race_files, race_from_file
from .brute_force import enumerate_race

# Some draws repeat an earlier race, so more are drawn than the number of distinct races required.
DRAWN = 2500
DISTINCT = 2000
COMPARISON = settings(derandomize=True, database=None, deadline=None, max_examples=DRAWN)


@COMPARISON
@given(race_files())
def test_audit_and_oracle_agree_on_consistency_both_bounds_and_the_possible_outcomes(
    race_file: RaceFile,
) -> None:
    answer = enumerate_race(race_file)
    report = audit(race_from_file(race_file))
    assert (report.verdict is not Verdict.INCONSISTENT) is answer.consistent
    gap = None if report.gap is None else (report.gap.lo, report.gap.hi)
    assert gap == ((answer.lower, answer.upper) if answer.consistent else None)
    assert {outcome.value for outcome in report.possible} == answer.outcomes


def test_the_compared_races_are_2000_distinct_ones_with_every_verdict_in_at_least_5_percent() -> None:
    verdicts: Counter[Verdict] = Counter()
    distinct: set[str] = set()

    @COMPARISON
    @given(race_files())
    def draw(race_file: RaceFile) -> None:
        distinct.add(repr(race_file))
        verdicts[audit(race_from_file(race_file)).verdict] += 1

    draw()
    drawn = verdicts.total()
    assert len(distinct) >= DISTINCT
    rare = {verdict.value: verdicts[verdict] for verdict in Verdict if verdicts[verdict] * 20 < drawn}
    assert rare == {}
