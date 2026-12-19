"""Expected answers come from SPEC.md sections 2, 4 and 6.

Section 6 prints the scenario counts only for 6.1. The other counts are derived in comments from the model of
section 2: a scenario is one choice of every correction and every event time, so the count is a sum over the
allowed corrections of the product of the numbers of allowed times of each event.

The limit on the work of the oracle is not part of SPEC.md. Its step counts follow the rule written above the
tests of the refusal.
"""

from __future__ import annotations

import ast
import itertools
import sys
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

from . import brute_force
from .brute_force import OracleAnswer, enumerate_race, estimated_steps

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


# Direction of the corrections and of the sync
#
# The races above keep their answers when every correction changes sign and every sync is read the other
# way round, because their clock intervals are symmetric around zero or the race is symmetric itself.
# These are not.


def test_a_correction_is_added_to_the_reading() -> None:
    # T(A) = 0 + C(p) = 0 and T(B) = 0 + C(q) = 2.
    exact_clocks = race(
        [clock("p", 0, 0), clock("q", 2, 2)],
        [observation("a", "A", "p", 0, 0), observation("b", "B", "q", 0, 0)],
    )
    assert enumerate_race(exact_clocks) == consistent((2, 2), "A_PROVEN", 1)


def test_clocks_with_unequal_intervals_away_from_zero_shift_the_gap_by_their_difference() -> None:
    # gap = (C(q) - C(p)) + (error of b - error of a). C(q) - C(p) lies in [4 - 2, 7 - 1] = [2, 6] and the
    # difference of errors in [-2, 2], so the gap lies in [0, 8]. 2 * 4 corrections, 3 times of A and 3 of B.
    unequal_clocks = race(
        [clock("p", 1, 2), clock("q", 4, 7)],
        [observation("a", "A", "p", 100, 1), observation("b", "B", "q", 100, 1)],
    )
    assert enumerate_race(unequal_clocks) == consistent((0, 8), "A_OR_TIE", 2 * 4 * 3 * 3)


def test_a_sync_bounds_the_correction_of_its_target_minus_that_of_its_source() -> None:
    # C(q) - C(p) in [3, 5] with C(p) = 0 leaves C(q) in [3, 5] of its [-4, 10]. T(A) = 100 and
    # T(B) = 100 + C(q), so the gap is C(q). Without the sync it would lie in [-4, 10].
    positive_sync = race(
        [clock("p", 0, 0), clock("q", -4, 10)],
        [observation("a", "A", "p", 100, 0), observation("b", "B", "q", 100, 0)],
        [sync("s", "p", "q", 3, 5)],
    )
    assert enumerate_race(positive_sync) == consistent((3, 5), "A_PROVEN", 3)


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


# C(p), C(q), T(A), T(B), T(F): two beyond the listed values on every side.
HAND_BOX = (range(-2, 4), range(-2, 4), range(8, 14), range(8, 14), range(17, 25))


def satisfies(race_file: dict[str, Any], corrections: dict[str, int], times: dict[str, int]) -> bool:
    """Every measurement of the race, written as the inequality of SPEC.md section 2."""
    for measurement in race_file["clocks"]:
        lo, hi = measurement["correction"]
        if not lo <= corrections[measurement["id"]] <= hi:
            return False
    for measurement in race_file["observations"]:
        reading, error = measurement["reading"], measurement["error"]
        offset = times[measurement["event"]] - corrections[measurement["clock"]]
        if not reading - error <= offset <= reading + error:
            return False
    for measurement in race_file["sync"]:
        lo, hi = measurement["range"]
        if not lo <= corrections[measurement["to"]] - corrections[measurement["from"]] <= hi:
            return False
    return True


def hand_race_holds(scenario: tuple[int, ...]) -> bool:
    correction_p, correction_q, time_a, time_b, time_f = scenario
    corrections = {"p": correction_p, "q": correction_q}
    return satisfies(HAND_RACE, corrections, {"A": time_a, "B": time_b, "F": time_f})


def test_every_scenario_listed_by_hand_satisfies_every_measurement() -> None:
    assert [scenario for scenario in HAND_SCENARIOS if not hand_race_holds(scenario)] == []


def test_no_other_scenario_near_the_listed_ones_satisfies_the_measurements() -> None:
    for values, box in zip(zip(*HAND_SCENARIOS), HAND_BOX):
        assert box.start < min(values) and max(values) < box.stop - 1
    found = [scenario for scenario in itertools.product(*HAND_BOX) if hand_race_holds(scenario)]
    assert sorted(found) == sorted(HAND_SCENARIOS)


def test_small_race_agrees_with_its_scenarios_listed_by_hand() -> None:
    assert len(set(HAND_SCENARIOS)) == len(HAND_SCENARIOS)
    gaps = [time_b - time_a for _, _, time_a, time_b, _ in HAND_SCENARIOS]
    assert (min(gaps), max(gaps)) == (-1, 0)
    assert enumerate_race(HAND_RACE) == consistent((-1, 0), "B_OR_TIE", len(HAND_SCENARIOS))


def test_enumeration_detects_a_missing_interior_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    # With A fixed at zero, omitting B = 2 keeps the endpoints and all outcome signs unchanged.
    measured = race(
        [clock("c", 0, 0)],
        [observation("a", "A", "c", 0, 0), observation("b", "B", "c", 2, 1)],
    )
    assert enumerate_race(measured) == consistent((1, 3), "A_PROVEN", 3)
    times = brute_force._event_times
    monkeypatch.setattr(brute_force, "_event_times", lambda obs, cs: [t for t in times(obs, cs) if t != 2])
    with pytest.raises(AssertionError):
        enumerate_race(measured)


# Refusal of an oversized race
#
# Before it builds anything, the oracle estimates its work in steps. For every combination of corrections
# it takes one step for each clock and each sync, one for each observation at each time of the window
# scanned for its event, and one for each pair of times of the two queried events. The window scanned for
# an event has 2 * error + 1 times, for the observation of that event with the least error.
# Above 800 000 steps the race is refused. Each combination takes at least four steps: one clock, a window
# of A, a window of B and a pair, so more than 200 000 combinations are always refused.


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


def wide_windows(*extra: dict[str, Any]) -> dict[str, Any]:
    """One exact clock, A with error 399 and B with error 499, both read at 0."""
    return race(
        [clock("c", 0, 0)],
        [observation("a", "A", "c", 0, 399), observation("b", "B", "c", 0, 499), *extra],
    )


@pytest.mark.parametrize(
    ("oracle_race", "steps"),
    [
        # 5 * 5 combinations, each: 2 clocks + 1 sync + 3 times of A + 3 of B + 3 * 3 pairs.
        pytest.param(photo_finish(-2, 2), 25 * (2 + 1 + 3 + 3 + 9), id="photo-finish"),
        # 2 * 2 combinations, each: 2 clocks + 1 sync + 1 time of A + 1 of B + 3 of F for 2 observations
        # + 1 pair.
        pytest.param(HAND_RACE, 4 * (2 + 1 + 1 + 1 + 3 * 2 + 1), id="hand-race"),
        # 10 combinations, each: 1 clock + 3 times of A for 2 observations + 5 of B + 3 * 5 pairs.
        pytest.param(
            race(
                [clock("c", 0, 9)],
                [
                    observation("a1", "A", "c", 0, 5),
                    observation("a2", "A", "c", 0, 1),
                    observation("b", "B", "c", 0, 2),
                ],
            ),
            10 * (1 + 3 * 2 + 5 + 3 * 5),
            id="window-of-the-least-error",
        ),
        pytest.param(wide_windows(), 800_000, id="wide-windows"),
        pytest.param(
            race(
                [clock("c", -(10**12), 10**12)],
                [observation("a", "A", "c", 0, 0), observation("b", "B", "c", 0, 0)],
            ),
            (2 * 10**12 + 1) * 4,
            id="numbers-at-the-race-limit",
        ),
    ],
)
def test_the_work_is_estimated_from_corrections_windows_and_pairs(
    oracle_race: dict[str, Any], steps: int
) -> None:
    assert estimated_steps(oracle_race) == steps


def test_race_estimated_at_exactly_800_000_steps_is_enumerated() -> None:
    # One combination: 1 clock + 799 times of A + 999 times of B + 799 * 999 pairs = 800 000 steps.
    # T(A) in [-399, 399] and T(B) in [-499, 499], each pair one scenario.
    assert enumerate_race(wide_windows()) == consistent((-898, 898), "UNDECIDED", 799 * 999)


@pytest.mark.parametrize(
    "oversized",
    [
        # 800 000 steps as above + 1 time of F.
        pytest.param(wide_windows(observation("f", "F", "c", 0, 0)), id="one-step-past-the-limit"),
        # 800 000 steps as above + 799 for checking the second observation of A at each of its times.
        pytest.param(wide_windows(observation("a2", "A", "c", 0, 399)), id="second-observation-of-a"),
        # 1 + 200 001 + 200 001 + 200 001 * 200 001 steps, all but 4 of them in the windows and the pairs.
        pytest.param(
            race(
                [clock("c", 0, 0)],
                [observation("a", "A", "c", 0, 100_000), observation("b", "B", "c", 0, 100_000)],
            ),
            id="errors-of-100-000",
        ),
        pytest.param(
            race(
                [clock("c", 0, 0)],
                [
                    observation("a", "A", "c", 0, 0),
                    observation("b", "B", "c", 0, 0),
                    observation("f", "F", "c", 0, 10**12),
                ],
            ),
            id="window-outside-the-query-at-the-race-limit",
        ),
    ],
)
def test_race_estimated_above_800_000_steps_is_refused_at_once(oversized: dict[str, Any]) -> None:
    started = time.monotonic()
    with pytest.raises(ValueError):
        enumerate_race(oversized)
    assert time.monotonic() - started < 1


# Independence from the product


# importlib and __import__ load modules whose names no import statement shows.
DYNAMIC_IMPORT_MODULE = "importlib"
DYNAMIC_IMPORT_NAME = "__import__"


def import_problems(source: str) -> list[str]:
    """What in the source could reach the product: anything but plain imports of the standard library."""
    problems = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name) and node.id == DYNAMIC_IMPORT_NAME:
            problems.append(node.id)
        elif isinstance(node, ast.Attribute) and node.attr == DYNAMIC_IMPORT_NAME:
            problems.append(node.attr)
        elif isinstance(node, ast.ImportFrom) and (node.level != 0 or node.module is None):
            problems.append("." * node.level + (node.module or ""))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            modules = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module]
            problems.extend(module for module in modules if not is_plain_standard_module(module))
    return problems


def is_plain_standard_module(module: str) -> bool:
    top = module.partition(".")[0]
    return top in sys.stdlib_module_names and top != DYNAMIC_IMPORT_MODULE


def test_oracle_imports_only_the_standard_library_and_nothing_from_the_product() -> None:
    source = ORACLE_SOURCE.read_text(encoding="utf-8")
    assert import_problems(source) == []
    assert "finishproof" not in source.lower()


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("import finishproof\n", id="the product"),
        pytest.param("import finishproof.domain.solver as solver\n", id="a module of the product"),
        pytest.param("from finishproof.domain import solver\n", id="from the product"),
        pytest.param("def later():\n    import finishproof\n", id="inside a function"),
        pytest.param("from . import brute_force\n", id="relative"),
        pytest.param("import hypothesis\n", id="outside the standard library"),
        pytest.param("import importlib\n", id="importlib"),
        pytest.param("import importlib.util\n", id="a module of importlib"),
        pytest.param("from importlib import import_module\n", id="from importlib"),
        pytest.param("solver = __import__('finish' + 'proof')\n", id="__import__"),
        pytest.param(
            "import builtins\nsolver = builtins.__import__('finish' + 'proof')\n", id="builtins.__import__"
        ),
    ],
)
def test_the_import_check_rejects_what_could_reach_the_product(source: str) -> None:
    assert import_problems(source) != []


def test_the_import_check_accepts_standard_modules() -> None:
    assert import_problems("import itertools\nimport collections.abc\nfrom math import prod\n") == []
