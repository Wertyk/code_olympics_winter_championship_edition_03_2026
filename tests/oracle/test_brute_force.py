"""Expected answers come from SPEC.md sections 2, 4 and 6.

Section 6 prints the scenario counts only for 6.1. The other counts are derived in comments from the model of
section 2: a scenario is one choice of every correction and every event time, so the count is a sum over the
allowed corrections of the product of the numbers of allowed times of each event.
"""

from __future__ import annotations

import ast
import sys
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

from .brute_force import OracleAnswer, enumerate_race

ORACLE_SOURCE = Path(__file__).with_name("brute_force.py")

# SPEC.md section 4, column "Possible outcomes".
POSSIBLE_OUTCOMES: dict[str, frozenset[str]] = {
    "A_PROVEN": frozenset({"A"}),
    "B_PROVEN": frozenset({"B"}),
    "TIE_PROVEN": frozenset({"TIE"}),
    "A_OR_TIE": frozenset({"A", "TIE"}),
    "B_OR_TIE": frozenset({"B", "TIE"}),
    "UNDECIDED": frozenset({"A", "TIE", "B"}),
}

INCONSISTENT = OracleAnswer(consistent=False, lower=None, upper=None, outcomes=frozenset(), scenarios=0)


def clock(clock_id: str, lo: int, hi: int) -> dict[str, Any]:
    return {"id": clock_id, "correction": [lo, hi]}


def observation(observation_id: str, event: str, clock_id: str, reading: int, error: int) -> dict[str, Any]:
    return {"id": observation_id, "event": event, "clock": clock_id, "reading": reading, "error": error}


def sync(sync_id: str, source: str, target: str, lo: int, hi: int) -> dict[str, Any]:
    return {"id": sync_id, "from": source, "to": target, "range": [lo, hi]}


def race(
    clocks: Iterable[dict[str, Any]],
    observations: Iterable[dict[str, Any]],
    syncs: Iterable[dict[str, Any]] = (),
    query: tuple[str, str] = ("A", "B"),
) -> dict[str, Any]:
    return {
        "version": 1,
        "unit": "ms",
        "clocks": list(clocks),
        "observations": list(observations),
        "sync": list(syncs),
        "query": list(query),
    }


def consistent(gap: tuple[int, int], verdict: str, scenarios: int) -> OracleAnswer:
    lower, upper = gap
    return OracleAnswer(
        consistent=True, lower=lower, upper=upper, outcomes=POSSIBLE_OUTCOMES[verdict], scenarios=scenarios
    )


def photo_finish(sync_lo: int, sync_hi: int, query: tuple[str, str] = ("A", "B")) -> dict[str, Any]:
    """The race of SPEC.md section 3 with another sync range."""
    return race(
        [clock("left", -2, 2), clock("right", -2, 2)],
        [observation("o1", "A", "left", 10000, 1), observation("o2", "B", "right", 10005, 1)],
        [sync("s1", "left", "right", sync_lo, sync_hi)],
        query,
    )


# 6.1


@pytest.mark.parametrize(
    ("k", "gap", "verdict", "scenarios"),
    [
        (4, (-1, 11), "UNDECIDED", 225),
        (3, (0, 10), "A_OR_TIE", 207),
        (2, (1, 9), "A_PROVEN", 171),
        (1, (2, 8), "A_PROVEN", 117),
        (0, (3, 7), "A_PROVEN", 45),
    ],
)
def test_photo_finish_gap_outcomes_and_scenario_count_follow_the_sync_range(
    k: int, gap: tuple[int, int], verdict: str, scenarios: int
) -> None:
    assert enumerate_race(photo_finish(-k, k)) == consistent(gap, verdict, scenarios)


# The query does not take part in any measurement, so swapping it keeps the same scenarios.
@pytest.mark.parametrize(
    ("k", "gap", "verdict", "scenarios"),
    [
        (3, (-10, 0), "B_OR_TIE", 207),
        (2, (-9, -1), "B_PROVEN", 171),
    ],
)
def test_swapped_query_negates_the_gap_and_keeps_the_scenarios(
    k: int, gap: tuple[int, int], verdict: str, scenarios: int
) -> None:
    assert enumerate_race(photo_finish(-k, k, query=("B", "A"))) == consistent(gap, verdict, scenarios)


# 6.2


def test_correction_shared_by_one_clock_cancels_out_of_the_gap() -> None:
    one_clock = race(
        [clock("c", -50, 50)],
        [observation("o1", "A", "c", 10000, 1), observation("o2", "B", "c", 10005, 1)],
    )
    # 101 corrections, 3 times of A and 3 times of B for each.
    assert enumerate_race(one_clock) == consistent((3, 7), "A_PROVEN", 101 * 3 * 3)


# 6.3


def test_equal_readings_with_no_error_on_one_clock_prove_a_tie() -> None:
    exact_tie = race(
        [clock("c", -5, 5)],
        [observation("o1", "A", "c", 10000, 0), observation("o2", "B", "c", 10000, 0)],
    )
    # 11 corrections, one time of each event for each.
    assert enumerate_race(exact_tie) == consistent((0, 0), "TIE_PROVEN", 11)


# 6.4


@pytest.mark.parametrize(
    ("flash_on_right", "gap", "verdict", "scenarios"),
    [
        # C(right) = C(left) - 3 keeps both in [-50, 50] for C(left) in [-47, 50]: 98 corrections,
        # 3 times of A, 3 of B and 1 of F for each.
        (5003, (0, 4), "A_OR_TIE", 98 * 3 * 3),
        # C(right) = C(left) - 2: C(left) in [-48, 50], 99 corrections.
        (5002, (1, 5), "A_PROVEN", 99 * 3 * 3),
    ],
)
def test_event_outside_the_query_restricts_the_clocks(
    flash_on_right: int, gap: tuple[int, int], verdict: str, scenarios: int
) -> None:
    shared_flash = race(
        [clock("left", -50, 50), clock("right", -50, 50)],
        [
            observation("o1", "A", "left", 10000, 1),
            observation("o2", "B", "right", 10005, 1),
            observation("f1", "F", "left", 5000, 0),
            observation("f2", "F", "right", flash_on_right, 0),
        ],
    )
    assert enumerate_race(shared_flash) == consistent(gap, verdict, scenarios)


# 6.5


def test_contradicting_measurements_leave_no_scenario() -> None:
    assert enumerate_race(photo_finish(10, 12)) == INCONSISTENT


# 6.6


@pytest.mark.parametrize(
    ("readings_of_a", "gap", "verdict", "scenarios"),
    [
        # 7 corrections; T(A) - C in [9999, 10001], T(B) - C in [10002, 10004].
        ((10000,), (1, 5), "A_PROVEN", 7 * 3 * 3),
        # T(A) - C in [10000, 10002].
        ((10001,), (0, 4), "A_OR_TIE", 7 * 3 * 3),
        # Both hold at once: T(A) - C in [10000, 10001], two times.
        ((10000, 10001), (1, 4), "A_PROVEN", 7 * 2 * 3),
    ],
)
def test_all_observations_of_one_event_hold_at_once(
    readings_of_a: tuple[int, ...], gap: tuple[int, int], verdict: str, scenarios: int
) -> None:
    observations_of_a = [
        observation(f"a{number}", "A", "c", reading, 1) for number, reading in enumerate(readings_of_a)
    ]
    two_readings = race([clock("c", -3, 3)], [*observations_of_a, observation("b", "B", "c", 10003, 1)])
    assert enumerate_race(two_readings) == consistent(gap, verdict, scenarios)


# A race small enough to write down every scenario.
#
# C(q) - C(p) in [-1, 0] rules out C(p) = 0, C(q) = 1. A and B have no error, so T(A) = 10 + C(p) and
# T(B) = 10 + C(q). F is outside the query; its time lies in [19, 21] + C(p) and in [19, 21] + C(q).
HAND_RACE = race(
    [clock("p", 0, 1), clock("q", 0, 1)],
    [
        observation("a", "A", "p", 10, 0),
        observation("b", "B", "q", 10, 0),
        observation("fp", "F", "p", 20, 1),
        observation("fq", "F", "q", 20, 1),
    ],
    [sync("s", "p", "q", -1, 0)],
)

# C(p), C(q), T(A), T(B), T(F)
HAND_SCENARIOS = [
    (0, 0, 10, 10, 19),
    (0, 0, 10, 10, 20),
    (0, 0, 10, 10, 21),
    (1, 0, 11, 10, 20),
    (1, 0, 11, 10, 21),
    (1, 1, 11, 11, 20),
    (1, 1, 11, 11, 21),
    (1, 1, 11, 11, 22),
]


def test_small_race_agrees_with_its_scenarios_listed_by_hand() -> None:
    assert len(set(HAND_SCENARIOS)) == len(HAND_SCENARIOS)
    gaps = [time_b - time_a for _, _, time_a, time_b, _ in HAND_SCENARIOS]
    assert (min(gaps), max(gaps)) == (-1, 0)
    assert enumerate_race(HAND_RACE) == consistent((-1, 0), "B_OR_TIE", len(HAND_SCENARIOS))


# Refusal of an oversized race


@pytest.mark.parametrize(
    "clocks",
    [
        pytest.param([clock("c", 0, 200_000)], id="one-past-the-limit"),
        pytest.param([clock("c", 0, 59), clock("d", 0, 59), clock("e", 0, 59)], id="product-over-clocks"),
        pytest.param([clock("c", -10**12, 10**12)], id="numbers-at-the-race-limit"),
    ],
)
def test_race_with_more_than_200_000_correction_combinations_is_refused_at_once(
    clocks: list[dict[str, Any]],
) -> None:
    oversized = race(clocks, [observation("o1", "A", "c", 0, 0), observation("o2", "B", "c", 1, 0)])
    started = time.monotonic()
    with pytest.raises(ValueError):
        enumerate_race(oversized)
    assert time.monotonic() - started < 1


def test_race_with_exactly_200_000_correction_combinations_is_enumerated() -> None:
    at_the_limit = race(
        [clock("c", 0, 199_999)],
        [observation("o1", "A", "c", 0, 0), observation("o2", "B", "c", 1, 0)],
    )
    # T(A) = C and T(B) = 1 + C for each of the 200 000 corrections.
    assert enumerate_race(at_the_limit) == consistent((1, 1), "A_PROVEN", 200_000)


# Independence from the product


def test_oracle_imports_only_the_standard_library_and_nothing_from_the_product() -> None:
    source = ORACLE_SOURCE.read_text(encoding="utf-8")
    imported: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(alias.name.partition(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0 and node.module is not None
            imported.add(node.module.partition(".")[0])
    assert imported <= sys.stdlib_module_names
    assert "finishproof" not in source.lower()
