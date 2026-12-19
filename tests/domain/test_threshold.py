"""The synchronisation threshold of SPEC.md section 7, on races whose answers are derived by hand.

The derivations are in the docstrings of tests/domain/races.py or next to the tests. The evidence is checked
with tests/evidence.py, which follows sections 2 and 5.1 and does not use the solver or the verifier.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from finishproof.domain.model import Query, Race, Step, UnknownSyncError
from finishproof.domain.solver import Conflict, Solution
from finishproof.domain.threshold import LARGEST_K, Threshold, ThresholdResult, find_threshold

from ..evidence import broken_measurements, closed_weight, gap_of
from .races import (
    LIMIT,
    clock,
    extreme_race,
    late_right_clock,
    observation,
    photo_finish,
    photo_finish_with_b_at_10001,
    photo_finish_with_second_sync,
    race,
    shared_clock,
    sync,
)

ALWAYS = ThresholdResult.ALWAYS
AT_MOST = ThresholdResult.AT_MOST
NEVER = ThresholdResult.NEVER
INCONSISTENT = ThresholdResult.INCONSISTENT
K = 2_000_000_000_000


def summary(found: Threshold) -> tuple[ThresholdResult, str | None, int | None, int | None]:
    return found.result, found.winner, found.k, found.smallest_consistent_k


def gap_at_evidence(found: Threshold) -> tuple[int, int]:
    assert isinstance(found.evidence, Solution)
    return found.evidence.lower, found.evidence.upper


def conflict_chain(found: Threshold) -> tuple[Step, ...]:
    assert found.conflict_below is not None
    return found.conflict_below.chain


def assert_scenario_of(race_: Race, k: int, found: Threshold) -> None:
    """The counterexample is a scenario of the race at k with the gap it claims."""
    counterexample = found.counterexample
    assert counterexample is not None
    limited = race_.with_sync_limit("s1", k)
    assert broken_measurements(limited, counterexample.scenario) == []
    assert gap_of(limited, counterexample.scenario) == counterexample.gap


def test_k_for_the_race_without_the_sync_is_2_000_000_000_000() -> None:
    assert LARGEST_K == K


# The examples of section 7


def test_the_photo_finish_proves_a_for_k_up_to_2_and_allows_a_tie_at_k_3() -> None:
    race_ = photo_finish()
    found = find_threshold(race_, "s1")
    assert summary(found) == (AT_MOST, "A", 2, 0)
    assert found.evidence_k == 2
    assert found.evidence_race == race_.with_sync_limit("s1", 2)
    assert gap_at_evidence(found) == (1, 9)
    # Section 6.1: at k = 3 the gap is [0, 10], so a scenario in which A does not win has gap 0.
    assert found.counterexample is not None
    assert (found.counterexample.k, found.counterexample.gap) == (3, 0)
    assert_scenario_of(race_, 3, found)
    assert found.conflict_below is None


def test_the_photo_finish_with_b_at_10001_never_proves_a_winner_and_its_evidence_is_at_k_0() -> None:
    found = find_threshold(photo_finish_with_b_at_10001(), "s1")
    assert summary(found) == (NEVER, None, None, 0)
    assert found.evidence_k == 0
    assert gap_at_evidence(found) == (-1, 3)
    assert found.counterexample is None
    assert found.conflict_below is None


def test_the_only_winning_k_can_be_the_first_consistent_k() -> None:
    # gap = 2 + C(right). At k = 0 there is no correction, at 1 only -1, at 2 also -2.
    measured = race(
        [clock("left", 0, 0), clock("right", -2, -1)],
        [observation("a", "A", "left", 0, 0), observation("b", "B", "right", 2, 0)],
        [sync("s1", "left", "right", 0, 0)],
    )
    found = find_threshold(measured, "s1")
    assert summary(found) == (AT_MOST, "A", 1, 1)
    assert found.evidence_k == 1
    assert gap_at_evidence(found) == (1, 1)
    assert closed_weight(measured, conflict_chain(found)) == -1
    assert found.counterexample is not None
    assert (found.counterexample.k, found.counterexample.gap) == (2, 0)
    assert_scenario_of(measured, 2, found)


def test_one_clock_with_an_unused_second_clock_and_a_sync_to_it_always_proves_a() -> None:
    # The clocks may agree exactly, so k = 0 is consistent; the shared correction cancels at every k.
    found = find_threshold(shared_clock(), "s1")
    assert summary(found) == (ALWAYS, "A", None, 0)
    assert found.evidence_k == K
    assert gap_at_evidence(found) == (3, 7)
    assert found.counterexample is None
    assert found.conflict_below is None


def test_the_late_right_clock_proves_a_for_k_from_3_to_4_with_a_conflict_at_k_2() -> None:
    race_ = late_right_clock()
    found = find_threshold(race_, "s1")
    assert summary(found) == (AT_MOST, "A", 4, 3)
    assert found.evidence_k == 4
    assert gap_at_evidence(found) == (1, 6)
    # At k = 5 the gap is [0, 6].
    assert found.counterexample is not None
    assert (found.counterexample.k, found.counterexample.gap) == (5, 0)
    assert_scenario_of(race_, 5, found)
    # C(right) <= -3, C(right) - C(left) >= -2 and C(left) >= 0 add up to 0 <= -1.
    assert closed_weight(race_.with_sync_limit("s1", 2), conflict_chain(found)) == -1


# The table of what each result carries


CARRIES = {
    # winner, k, smallest_consistent_k, counterexample
    ALWAYS: (True, False, True, False),
    AT_MOST: (True, True, True, True),
    NEVER: (False, False, True, False),
    INCONSISTENT: (False, False, False, False),
}


@pytest.mark.parametrize(
    ("race_", "result"),
    [
        pytest.param(shared_clock(), ALWAYS, id="always"),
        pytest.param(photo_finish(), AT_MOST, id="at most"),
        pytest.param(photo_finish_with_b_at_10001(), NEVER, id="never"),
        # Corrections within 2 ms of zero cannot differ by 10 ms (section 6.5), whatever k allows.
        pytest.param(photo_finish_with_second_sync("left", "right", 10, 12), INCONSISTENT, id="inconsistent"),
    ],
)
def test_each_result_carries_the_parts_of_section_7_and_its_evidence_is_about_the_k_of_the_table(
    race_: Race, result: ThresholdResult
) -> None:
    found = find_threshold(race_, "s1")
    assert found.result is result
    present = (
        found.winner is not None,
        found.k is not None,
        found.smallest_consistent_k is not None,
        found.counterexample is not None,
    )
    assert present == CARRIES[result]
    evidence_k = {ALWAYS: K, AT_MOST: found.k, NEVER: found.smallest_consistent_k, INCONSISTENT: K}[result]
    assert found.evidence_k == evidence_k
    assert found.evidence_race == race_.with_sync_limit("s1", evidence_k)
    assert isinstance(found.evidence, Conflict) is (result is INCONSISTENT)
    assert (found.smallest_consistent_scenario is not None) is (result is not INCONSISTENT)
    assert found.conflict_below is None


def test_the_conflict_of_an_inconsistent_race_is_one_of_the_race_without_the_sync() -> None:
    race_ = photo_finish_with_second_sync("left", "right", 10, 12)
    found = find_threshold(race_, "s1")
    assert isinstance(found.evidence, Conflict)
    # Section 6.5 with s2 in place of s1.
    assert closed_weight(race_.with_sync_limit("s1", K), found.evidence.chain) == -6


# The winner B


def test_with_the_query_swapped_the_winner_is_the_second_event_of_the_query_up_to_k_2() -> None:
    race_ = replace(photo_finish(), query=Query("B", "A"))
    found = find_threshold(race_, "s1")
    assert summary(found) == (AT_MOST, "A", 2, 0)
    # Section 6.1: [-9, -1] at k = 2, B_PROVEN, and [-10, 0] at k = 3, where B does not win only at gap 0.
    assert gap_at_evidence(found) == (-9, -1)
    assert found.counterexample is not None
    assert (found.counterexample.k, found.counterexample.gap) == (3, 0)
    assert_scenario_of(race_, 3, found)


def test_the_extreme_race_proves_b_for_k_from_1999999999998_to_1999999999999() -> None:
    race_ = extreme_race()
    found = find_threshold(race_, "s1")
    assert summary(found) == (AT_MOST, "B", 1_999_999_999_999, 1_999_999_999_998)
    assert found.evidence_k == 1_999_999_999_999
    assert gap_at_evidence(found) == (-2, -1)
    assert found.counterexample is not None
    assert (found.counterexample.k, found.counterexample.gap) == (K, 0)
    assert_scenario_of(race_, K, found)
    # C(left) <= -999999999999, C(right) - C(left) <= k and C(right) >= 999999999999 add up to
    # 0 <= k - 1999999999998.
    assert closed_weight(race_.with_sync_limit("s1", 1_999_999_999_997), conflict_chain(found)) == -1


def test_a_race_that_needs_k_2_000_000_000_000_to_be_consistent_has_that_as_smallest_consistent_k() -> None:
    # C(left) = -10**12 and C(right) = 10**12 differ by exactly K; A and B both happen at 0, a proven tie.
    race_ = replace(extreme_race(), clocks=(clock("left", -LIMIT, -LIMIT), clock("right", LIMIT, LIMIT)))
    found = find_threshold(race_, "s1")
    assert summary(found) == (NEVER, None, None, K)
    assert found.evidence_k == K
    assert gap_at_evidence(found) == (0, 0)
    assert closed_weight(race_.with_sync_limit("s1", K - 1), conflict_chain(found)) == -1


# Contradictions below the smallest consistent k


@pytest.mark.parametrize(
    ("reading_of_b", "result", "winner", "gap"),
    [
        pytest.param(10005, ALWAYS, "A", (3, 7), id="always"),
        pytest.param(10001, NEVER, None, (-1, 3), id="never"),
    ],
)
def test_a_race_contradictory_up_to_k_6_has_smallest_consistent_k_7_and_a_conflict_at_k_6(
    reading_of_b: int, result: ThresholdResult, winner: str | None, gap: tuple[int, int]
) -> None:
    # C(shared) = 0 and C(spare) in [7, 9]: s1 at [-k, k] needs k >= 7. The gap does not depend on k.
    race_ = shared_clock(correction=(0, 0), spare=(7, 9), reading_of_b=reading_of_b)
    found = find_threshold(race_, "s1")
    assert summary(found) == (result, winner, None, 7)
    assert gap_at_evidence(found) == gap
    # C(shared) <= 0, C(spare) - C(shared) <= 6 and C(spare) >= 7 add up to 0 <= -1.
    assert closed_weight(race_.with_sync_limit("s1", 6), conflict_chain(found)) == -1
    assert found.smallest_consistent_scenario is not None
    assert broken_measurements(race_.with_sync_limit("s1", 7), found.smallest_consistent_scenario) == []


# The range of the sync itself and the other syncs


@pytest.mark.parametrize(
    ("lo", "hi"),
    [
        pytest.param(10, 12, id="contradictory"),
        pytest.param(0, 0, id="exact"),
        pytest.param(-(10**12), 10**12, id="as wide as a file allows"),
        pytest.param(-(10**15), 10**15, id="wider than any file"),
    ],
)
def test_the_range_of_the_sync_in_the_race_has_no_influence(lo: int, hi: int) -> None:
    found = find_threshold(photo_finish(lo, hi), "s1")
    assert summary(found) == (AT_MOST, "A", 2, 0)
    assert found == find_threshold(photo_finish(), "s1")


@pytest.mark.parametrize(
    ("source", "target", "lo", "hi"),
    [
        pytest.param("left", "right", 3, 4, id="same direction"),
        pytest.param("right", "left", -4, -3, id="opposite direction"),
    ],
)
def test_a_second_sync_between_the_same_clocks_still_restricts_them(
    source: str, target: str, lo: int, hi: int
) -> None:
    # s2 keeps C(right) - C(left) in [3, 4]: s1 needs k >= 3, and the gap is 5 + [3, 4] + [-2, 2] at every k.
    found = find_threshold(photo_finish_with_second_sync(source, target, lo, hi), "s1")
    assert summary(found) == (ALWAYS, "A", None, 3)
    assert gap_at_evidence(found) == (6, 11)


@pytest.mark.parametrize("sync_id", ["s2", "S1", "left", "o1", "A"])
def test_a_sync_that_the_race_does_not_have_is_an_unknown_sync(sync_id: str) -> None:
    with pytest.raises(UnknownSyncError) as raised:
        find_threshold(photo_finish(), sync_id)
    assert raised.value.sync_id == sync_id
