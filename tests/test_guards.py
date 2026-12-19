"""Each check must pass on its own and fail with just one fault in memory."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest

from finishproof.adapters import strict_json
from finishproof.domain import constraints, solver, threshold, verdict, verifier
from finishproof.domain.model import Race, Verdict

from .adapters import test_strict_json
from .domain import test_constraints, test_solver, test_threshold
from .domain import test_verifier as forgeries
from .domain.races import clock, observation, race


def must_catch(
    target: object,
    name: str,
    fault: Callable[..., object],
    check: Callable[[], None],
    failure: type[BaseException] = AssertionError,
) -> None:
    check()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(target, name, fault)
        with pytest.raises(failure):
            check()


def test_zero_as_an_upper_bound_still_allows_a_tie() -> None:
    classify = verdict.classify

    def strict_at_zero(lower: int, upper: int) -> Verdict:
        # A non-loss for A is possible when upper >= 0.
        return classify(lower, upper) if upper > 0 else Verdict.B_PROVEN

    def check_swapped_photo_finish() -> None:
        assert verdict.classify(-10, 0) is Verdict.B_OR_TIE

    must_catch(verdict, "classify", strict_at_zero, check_swapped_photo_finish)


def test_zero_as_a_lower_bound_does_not_prove_a_win() -> None:
    classify = verdict.classify

    def count_tie_as_win(lower: int, upper: int) -> Verdict:
        return Verdict.A_PROVEN if lower >= 0 else classify(lower, upper)

    def check_photo_finish() -> None:
        assert verdict.classify(0, 10) is Verdict.A_OR_TIE

    must_catch(verdict, "classify", count_tie_as_win, check_photo_finish)


def test_the_lower_chain_detects_a_lost_minus_sign() -> None:
    pair = constraints._edge_pair

    def unsigned(measurement: constraints._Measurement) -> tuple[constraints.Edge, constraints.Edge]:
        upper, lower = pair(measurement)
        return upper, replace(lower, weight=measurement.lo)

    check = test_constraints.test_the_lower_chain_of_section_6_1_proves_a_gap_of_at_least_1
    must_catch(constraints, "_edge_pair", unsigned, check)


def test_the_intersection_detects_a_dropped_parallel_measurement() -> None:
    def last_edge_only(measured: Race) -> tuple[constraints.Edge, ...]:
        kept = {(edge.start, edge.end): edge for edge in constraints.edges_of(measured)}
        return tuple(kept.values())

    def check_both_readings() -> None:
        measured = race(
            [clock("c", -3, 3)],
            [
                observation("a1", "A", "c", 10000, 1),
                observation("a2", "A", "c", 10001, 1),
                observation("b", "B", "c", 10003, 1),
            ],
        )
        found = solver.solve(measured)
        assert isinstance(found, solver.Solution)
        assert (found.lower, found.upper) == (1, 4)

    must_catch(solver, "edges_of", last_edge_only, check_both_readings)


def test_the_one_clock_gap_detects_independent_corrections() -> None:
    solve = solver.solve

    def split_clock(measured: Race) -> solver.Solution | solver.Conflict:
        first, second = measured.observations
        copy = replace(measured.clocks[0], id="copy")
        observations = first, replace(second, clock=copy.id)
        return solve(replace(measured, clocks=(*measured.clocks, copy), observations=observations))

    def check_shared_correction() -> None:
        found = solver.solve(test_solver.one_clock())
        assert isinstance(found, solver.Solution)
        assert (found.lower, found.upper) == (3, 7)

    must_catch(solver, "solve", split_clock, check_shared_correction)


@pytest.mark.parametrize(
    ("skipped", "check"),
    [
        (
            "_scenario_violation",
            forgeries.test_an_out_of_range_correction_of_a_clock_with_no_observations_is_a_violation,
        ),
        (
            "_scenario_gap",
            forgeries.test_a_scenario_that_holds_but_reaches_the_other_bound_is_rejected_for_its_gap,
        ),
        (
            "_chain_weight",
            forgeries.test_a_lower_bound_that_the_lower_chain_does_not_add_up_to_is_rejected_for_its_weight,
        ),
        ("_open_cycle", forgeries.test_a_conflict_without_its_last_step_is_rejected_as_open),
        ("_cycle_weight", forgeries.test_a_conflict_of_weight_0_is_rejected_for_its_weight),
        ("_tie", forgeries.test_a_missing_tie_scenario_where_a_tie_is_possible_is_rejected),
    ],
)
def test_a_forgery_detects_a_missing_verifier_check(skipped: str, check: Callable[[], None]) -> None:
    must_catch(verifier, skipped, lambda *args: (), check)


def test_the_counterexample_detects_using_k_instead_of_k_plus_one() -> None:
    counterexample = threshold._counterexample

    def one_early(measured: Race, winner: str, k: int, solution: solver.Solution) -> threshold.Counterexample:
        return counterexample(measured, winner, k - 1, solution)

    check = test_threshold.test_the_photo_finish_proves_a_for_k_up_to_2_and_allows_a_tie_at_k_3
    must_catch(threshold, "_counterexample", one_early, check)


def test_the_duplicate_key_check_detects_a_reader_that_keeps_the_first_value() -> None:
    document = strict_json._Parser.document

    def forget_duplicates(parser: strict_json._Parser) -> strict_json.JsonValue:
        value = document(parser)
        parser.repeated_key = None
        return value

    def check_duplicate_key() -> None:
        test_strict_json.test_a_key_that_appears_twice_in_one_object_is_refused_at_its_path(
            '{"outer":{"x":1,"x":2}}', ("outer", "x")
        )

    must_catch(strict_json._Parser, "document", forget_duplicates, check_duplicate_key, pytest.fail.Exception)
