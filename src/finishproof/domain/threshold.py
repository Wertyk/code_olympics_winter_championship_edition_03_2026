"""The synchronisation threshold of SPEC.md section 7: up to which k a winner stays proven when the range of
one sync is replaced by [-k, k].

A larger k only adds scenarios. So the values of k that have a scenario run from the smallest consistent k up
to LARGEST_K, and the values that prove a winner run from the smallest consistent k up to the threshold, or
there are none. Each end is found by a binary search over 0 to LARGEST_K, about 41 runs of the solver, and
never by stepping through the values.

The range of the sync in the race is never read. Every other measurement, also another sync between the same
two clocks, stays as it is.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum

from finishproof.domain.model import Race, Scenario, Verdict
from finishproof.domain.solver import Conflict, Solution, solve
from finishproof.domain.verdict import classify

# No two corrections of a race file differ by more, so at this k the sync restricts nothing: the race at
# LARGEST_K is the race without the sync, and no larger k needs to be considered.
LARGEST_K = 2_000_000_000_000


class ThresholdResult(Enum):
    ALWAYS = "ALWAYS"
    AT_MOST = "AT_MOST"
    NEVER = "NEVER"
    INCONSISTENT = "INCONSISTENT"


@dataclass(frozen=True, slots=True)
class Counterexample:
    """A scenario of the race at `k` in which the winner does not win. `gap` is the gap of that scenario."""

    k: int
    gap: int
    scenario: Scenario


@dataclass(frozen=True, slots=True)
class Threshold:
    """The answer of section 7 for one sync, and what the solver found as evidence for it.

    `evidence` is the outcome of the solver for `evidence_race`, the race at `evidence_k`: LARGEST_K for
    ALWAYS and INCONSISTENT, `k` for AT_MOST and `smallest_consistent_k` for NEVER. `counterexample` is set
    only for AT_MOST and lies at k + 1. `smallest_consistent_scenario` is a scenario of the race at
    `smallest_consistent_k`, and `conflict_below` the conflict of the race at smallest_consistent_k - 1 when
    that is not negative; together they show that this k is consistent and no smaller one is.
    """

    result: ThresholdResult
    winner: str | None
    k: int | None
    smallest_consistent_k: int | None
    evidence_k: int
    evidence_race: Race
    evidence: Solution | Conflict
    counterexample: Counterexample | None
    smallest_consistent_scenario: Scenario | None
    conflict_below: Conflict | None


def find_threshold(race: Race, sync_id: str) -> Threshold:
    """The threshold of the sync `sync_id`; UnknownSyncError if the race has no sync with this identifier."""
    search = _Search(race, sync_id)
    widest = search.solved_at(LARGEST_K)
    if isinstance(widest, Conflict):
        return Threshold(
            result=ThresholdResult.INCONSISTENT,
            winner=None,
            k=None,
            smallest_consistent_k=None,
            evidence_k=LARGEST_K,
            evidence_race=search.race_at(LARGEST_K),
            evidence=widest,
            counterexample=None,
            smallest_consistent_scenario=None,
            conflict_below=None,
        )
    consistency = search.consistency(widest)
    winner_without_sync = _winner(race, widest)
    if winner_without_sync is not None:
        return search.answer(consistency, ThresholdResult.ALWAYS, winner_without_sync, LARGEST_K, widest)
    # Every scenario at a smaller k is a scenario at a larger k. So where a winner is proven, every smaller
    # consistent k has only scenarios in which that winner wins, and at least one: it proves the same winner.
    # The winner at the smallest consistent k is therefore the winner of every k up to the threshold, and the
    # search for the threshold only needs to ask whether some winner is proven.
    winner = _winner(race, consistency.solution)
    if winner is None:
        return search.answer(consistency, ThresholdResult.NEVER, None, consistency.k, consistency.solution)
    past, at_past = _smallest(search.unproven_at, consistency.k + 1, LARGEST_K, widest)
    k = past - 1
    at_k = consistency.solution if k == consistency.k else search.solved_at(k)
    counterexample = _counterexample(race, winner, past, at_past)
    return search.answer(consistency, ThresholdResult.AT_MOST, winner, k, at_k, counterexample)


@dataclass(frozen=True, slots=True)
class _Consistency:
    """The smallest consistent k, the solution there, and the conflict one below it unless the k is 0."""

    k: int
    solution: Solution
    conflict_below: Conflict | None


class _Search:
    """The race of one sync at any k, and what the solver finds for it."""

    def __init__(self, race: Race, sync_id: str) -> None:
        self._race = race
        self._sync_id = sync_id

    def race_at(self, k: int) -> Race:
        return self._race.with_sync_limit(self._sync_id, k)

    def solved_at(self, k: int) -> Solution | Conflict:
        return solve(self.race_at(k))

    def consistent_at(self, k: int) -> Solution | None:
        outcome = self.solved_at(k)
        return outcome if isinstance(outcome, Solution) else None

    def unproven_at(self, k: int) -> Solution | None:
        solution = self.consistent_at(k)
        return solution if solution is not None and _winner(self._race, solution) is None else None

    def consistency(self, widest: Solution) -> _Consistency:
        """The smallest consistent k, given the solution at LARGEST_K."""
        k, solution = _smallest(self.consistent_at, 0, LARGEST_K, widest)
        below = None if k == 0 else self.solved_at(k - 1)
        return _Consistency(k, solution, below if isinstance(below, Conflict) else None)

    def answer(
        self,
        consistency: _Consistency,
        result: ThresholdResult,
        winner: str | None,
        evidence_k: int,
        evidence: Solution | Conflict,
        counterexample: Counterexample | None = None,
    ) -> Threshold:
        """The answer for a race that is consistent at LARGEST_K."""
        return Threshold(
            result=result,
            winner=winner,
            k=evidence_k if result is ThresholdResult.AT_MOST else None,
            smallest_consistent_k=consistency.k,
            evidence_k=evidence_k,
            evidence_race=self.race_at(evidence_k),
            evidence=evidence,
            counterexample=counterexample,
            smallest_consistent_scenario=consistency.solution.lower_scenario,
            conflict_below=consistency.conflict_below,
        )


def _smallest(
    found_at: Callable[[int], Solution | None], lo: int, hi: int, at_hi: Solution
) -> tuple[int, Solution]:
    """The smallest k from lo to hi at which `found_at` finds a solution, and that solution.

    `at_hi` is what it finds at hi. Only `hi` ever moves to a k with a solution, so the k returned has one
    whatever `found_at` does; it is the smallest when, as here, a solution at k means one at every larger k.
    """
    while lo < hi:
        middle = (lo + hi) // 2
        found = found_at(middle)
        if found is None:
            lo = middle + 1
        else:
            hi, at_hi = middle, found
    return hi, at_hi


def _winner(race: Race, solution: Solution) -> str | None:
    """The event that wins in every scenario, if one does."""
    verdict = classify(solution.lower, solution.upper)
    if verdict is Verdict.A_PROVEN:
        return race.query.first
    if verdict is Verdict.B_PROVEN:
        return race.query.second
    return None


def _counterexample(race: Race, winner: str, k: int, solution: Solution) -> Counterexample:
    # No winner is proven at k, so the bound on the side of the winner reaches a gap in which it does not win.
    if winner == race.query.first:
        return Counterexample(k, solution.lower, solution.lower_scenario)
    return Counterexample(k, solution.upper, solution.upper_scenario)
