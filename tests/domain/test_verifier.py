"""The verifier of SPEC.md section 5.4, on certificates written by hand from sections 5 and 6.

Every rejection starts from a certificate that the verifier accepts and changes one thing in it, or in the
race it is checked against. Certificates of the solver serve only as valid starting points. Whether a
certificate is right is decided from SPEC.md here, and by the oracle in tests/oracle/test_verifier_*.py.
"""

from __future__ import annotations

import re
import time
from dataclasses import replace
from typing import Any

import pytest

from finishproof.domain.certificate import (
    Certificate,
    Chains,
    ConflictCertificate,
    ProvenCertificate,
    Scenarios,
)
from finishproof.domain.certify import certify
from finishproof.domain.model import Interval, MeasurementKind, Query, Race, Scenario, Side, Step, Verdict
from finishproof.domain.solver import solve
from finishproof.domain.verifier import Reason, Rejection, verify, verify_scenario
from finishproof.domain import verifier as verifier_module

from .races import clock, limit_race, observation, photo_finish, race, sync

QUERY = Query("A", "B")


def step(kind: str, id_: str, side: str) -> Step:
    """A step as section 5.1 writes it: {"kind": kind, "id": id_, "side": side}."""
    return Step(MeasurementKind(kind), id_, Side(side))


def scenario(corrections: dict[str, int], times: dict[str, int]) -> Scenario:
    return Scenario(corrections, times)


# Section 6.1 with k = 2: the chains of its tables and the scenarios of section 5.2.
LOWER_CHAIN_K2 = (
    step("observation", "o2", "lower"),
    step("sync", "s1", "lower"),
    step("observation", "o1", "upper"),
)
UPPER_CHAIN_K2 = (
    step("observation", "o1", "lower"),
    step("sync", "s1", "upper"),
    step("observation", "o2", "upper"),
)
LOWER_SCENARIO_K2 = scenario({"left": 2, "right": 0}, {"A": 10003, "B": 10004})
UPPER_SCENARIO_K2 = scenario({"left": -2, "right": 0}, {"A": 9997, "B": 10006})
PHOTO_FINISH_K2 = ProvenCertificate(
    query=QUERY,
    verdict=Verdict.A_PROVEN,
    gap=Interval(1, 9),
    chains=Chains(lower=LOWER_CHAIN_K2, upper=UPPER_CHAIN_K2),
    scenarios=Scenarios(lower=LOWER_SCENARIO_K2, upper=UPPER_SCENARIO_K2, tie=None),
)

# Section 6.1 with k = 3, gap [0, 10]: the chains of k = 2 with s1 weighing 3, and scenarios at both bounds.
# The lower scenario has gap 0, so it serves as the tie scenario too.
TIED_SCENARIO_K3 = scenario({"left": 2, "right": -1}, {"A": 10003, "B": 10003})
PHOTO_FINISH_K3 = ProvenCertificate(
    query=QUERY,
    verdict=Verdict.A_OR_TIE,
    gap=Interval(0, 10),
    chains=Chains(lower=LOWER_CHAIN_K2, upper=UPPER_CHAIN_K2),
    scenarios=Scenarios(
        lower=TIED_SCENARIO_K3,
        upper=scenario({"left": -2, "right": 1}, {"A": 9997, "B": 10007}),
        tie=TIED_SCENARIO_K3,
    ),
)

# Section 6.5: the conflict of its table.
CONFLICT_6_5 = (
    step("clock", "right", "upper"),
    step("sync", "s1", "lower"),
    step("clock", "left", "lower"),
)
CONTRADICTION = ConflictCertificate(QUERY, CONFLICT_6_5)


def numbers(detail: str) -> set[int]:
    return {int(found) for found in re.findall(r"-?\d+", detail)}


def words(detail: str) -> set[str]:
    return set(re.findall(r"\w+", detail))


def rejection(race_: Race, valid: Certificate, changed: Certificate) -> Rejection:
    """The rejection of the changed certificate, after making sure that the valid one is accepted."""
    assert verify(race_, valid) is None
    found = verify(race_, changed)
    assert found is not None
    assert isinstance(found.detail, str) and found.detail.strip() and found.detail.isascii()
    return found


def solved(race_: Race) -> Certificate:
    return certify(race_, solve(race_))


def with_chains(certificate: ProvenCertificate, **chains: tuple[Step, ...]) -> ProvenCertificate:
    return replace(certificate, chains=replace(certificate.chains, **chains))


def with_scenarios(certificate: ProvenCertificate, **scenarios: Any) -> ProvenCertificate:
    """The certificate with the named scenarios replaced; `tie=None` leaves the tie scenario out."""
    return replace(certificate, scenarios=replace(certificate.scenarios, **scenarios))


# Acceptance


def test_the_certificate_written_by_hand_from_section_6_1_is_accepted() -> None:
    assert verify(photo_finish(-2, 2), PHOTO_FINISH_K2) is None


def test_the_certificate_written_by_hand_for_k_3_is_accepted() -> None:
    assert verify(photo_finish(-3, 3), PHOTO_FINISH_K3) is None


def test_the_conflict_written_by_hand_from_section_6_5_is_accepted() -> None:
    assert verify(photo_finish(10, 12), CONTRADICTION) is None


def test_the_certificate_of_section_6_1_with_the_query_swapped_is_accepted_for_the_swapped_race() -> None:
    original = photo_finish(-2, 2)
    race_ = race(original.clocks, original.observations, original.syncs, ("B", "A"))
    swapped = replace(
        PHOTO_FINISH_K2,
        query=Query("B", "A"),
        verdict=Verdict.B_PROVEN,
        gap=Interval(-9, -1),
        chains=Chains(lower=UPPER_CHAIN_K2, upper=LOWER_CHAIN_K2),
        scenarios=Scenarios(lower=UPPER_SCENARIO_K2, upper=LOWER_SCENARIO_K2, tie=None),
    )
    assert verify(race_, swapped) is None


def test_a_swapped_photo_finish_with_upper_bound_zero_requires_a_tie_witness() -> None:
    # Section 6.1 at k = 3. Swapping the query reverses the two bounds and keeps the tie.
    swapped = replace(photo_finish(-3, 3), query=Query("B", "A"))
    proof = ProvenCertificate(
        swapped.query,
        Verdict.B_OR_TIE,
        Interval(-10, 0),
        Chains(UPPER_CHAIN_K2, LOWER_CHAIN_K2),
        Scenarios(PHOTO_FINISH_K3.scenarios.upper, TIED_SCENARIO_K3, TIED_SCENARIO_K3),
    )
    assert rejection(swapped, proof, with_scenarios(proof, tie=None)).reason is Reason.R_TIE


def test_the_same_witness_proves_both_bounds_and_the_tie_in_section_6_3() -> None:
    measured = race(
        [clock("c", -5, 5)],
        [observation("a", "A", "c", 10000, 0), observation("b", "B", "c", 10000, 0)],
    )
    lower = (step("observation", "b", "lower"), step("observation", "a", "upper"))
    upper = (step("observation", "a", "lower"), step("observation", "b", "upper"))
    tied = scenario({"c": 0}, {"A": 10000, "B": 10000})
    proof = ProvenCertificate(
        QUERY, Verdict.TIE_PROVEN, Interval(0, 0), Chains(lower, upper), Scenarios(tied, tied, tied)
    )
    assert rejection(measured, proof, replace(proof, verdict=Verdict.B_OR_TIE)).reason is Reason.R_VERDICT


def test_a_chain_that_visits_nodes_twice_is_accepted_when_it_adds_up() -> None:
    # With k = 0, s1 upper and s1 lower weigh 0 each, so going back and forth along s1 keeps the weight 7.
    race_ = photo_finish(0, 0)
    valid = solved(race_)
    assert isinstance(valid, ProvenCertificate)
    assert valid.gap == Interval(3, 7)
    detour = (
        step("observation", "o1", "lower"),
        step("sync", "s1", "upper"),
        step("sync", "s1", "lower"),
        step("sync", "s1", "upper"),
        step("observation", "o2", "upper"),
    )
    assert verify(race_, with_chains(valid, upper=detour)) is None


def test_a_shortest_chain_other_than_the_one_of_the_solver_is_accepted() -> None:
    # With corrections in [-1, 1], going through ZERO weighs 1 + 1, as much as s1 lower with k = 2.
    race_ = race(
        [clock("left", -1, 1), clock("right", -1, 1)],
        photo_finish().observations,
        [sync("s1", "left", "right", -2, 2)],
    )
    valid = solved(race_)
    assert isinstance(valid, ProvenCertificate)
    assert valid.gap.lo == 1
    through_zero = (
        step("observation", "o2", "lower"),
        step("clock", "right", "lower"),
        step("clock", "left", "upper"),
        step("observation", "o1", "upper"),
    )
    through_sync = LOWER_CHAIN_K2
    assert verify(race_, with_chains(valid, lower=through_zero)) is None
    assert verify(race_, with_chains(valid, lower=through_sync)) is None


@pytest.mark.parametrize(
    "conflict",
    [
        pytest.param(CONFLICT_6_5[1:] + CONFLICT_6_5[:1], id="starting at another step"),
        pytest.param(CONFLICT_6_5 + CONFLICT_6_5, id="going round twice"),
    ],
)
def test_another_closed_chain_of_negative_weight_is_accepted_as_a_conflict(
    conflict: tuple[Step, ...],
) -> None:
    assert verify(photo_finish(10, 12), ConflictCertificate(QUERY, conflict)) is None


# The conflict with a jump


def test_a_closed_conflict_of_negative_weight_whose_steps_do_not_meet_is_rejected_as_open() -> None:
    # T(A) - C(c) <= 0 and C(c) - T(B) <= -1 add up to -1, but the first ends at T(A) and the second starts at
    # T(B), so nothing cancels and they prove nothing: with C(c) = 0, T(A) = 0 and T(B) = 1 both hold.
    race_ = race([clock("c", 0, 0)], [observation("o1", "A", "c", 0, 0), observation("o2", "B", "c", 1, 0)])
    steps = (step("observation", "o1", "upper"), step("observation", "o2", "lower"))
    jump = ConflictCertificate(QUERY, steps)
    found = verify(race_, jump)
    assert found is not None
    assert found.reason is Reason.R_OPEN_CYCLE
    assert {"A", "B"} <= words(found.detail)


def test_a_step_from_an_event_to_a_clock_of_the_same_name_is_an_open_conflict() -> None:
    seen = [observation("a", "A", "A", 1, 0), observation("b", "B", "A", 2, 0)]
    race_ = race([clock("A", 0, 0)], seen)
    conflict = ConflictCertificate(QUERY, (step("observation", "a", "lower"),))
    found = verify(race_, conflict)
    assert found is not None
    assert found.reason is Reason.R_OPEN_CYCLE


# One rejection for each reason, in the order of section 5.4


def test_a_certificate_for_the_swapped_query_is_rejected_for_its_query() -> None:
    changed = replace(PHOTO_FINISH_K2, query=Query("B", "A"))
    assert rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed).reason is Reason.R_QUERY


def test_a_query_mismatch_identifies_both_pairs_of_events() -> None:
    changed = replace(PHOTO_FINISH_K2, query=Query("Start", "Finish"))
    found = rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed)
    assert found.reason is Reason.R_QUERY
    assert {"A", "B", "Start", "Finish"} <= words(found.detail)


def test_a_step_naming_a_sync_that_the_race_does_not_have_is_rejected_as_unknown() -> None:
    unknown = step("sync", "s2", "lower")
    changed = with_chains(PHOTO_FINISH_K2, lower=(LOWER_CHAIN_K2[0], unknown, LOWER_CHAIN_K2[2]))
    found = rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed)
    assert found.reason is Reason.R_UNKNOWN_STEP
    assert {"lower", "s2"} <= words(found.detail.lower())


def test_a_chain_without_its_middle_step_is_rejected_as_broken() -> None:
    changed = with_chains(PHOTO_FINISH_K2, lower=(LOWER_CHAIN_K2[0], LOWER_CHAIN_K2[2]))
    assert rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed).reason is Reason.R_BROKEN_CHAIN


def test_an_unknown_step_and_a_jump_at_the_same_place_identify_the_same_step() -> None:
    # Reversing s1 makes it start at C(right) after the first step ended at C(left).
    measured = photo_finish(-2, 2)
    first, _, last = UPPER_CHAIN_K2
    unknown = with_chains(PHOTO_FINISH_K2, upper=(first, step("sync", "absent", "upper"), last))
    jump = with_chains(PHOTO_FINISH_K2, upper=(first, step("sync", "s1", "lower"), last))
    missing = rejection(measured, PHOTO_FINISH_K2, unknown)
    broken = rejection(measured, PHOTO_FINISH_K2, jump)
    assert missing.reason is Reason.R_UNKNOWN_STEP
    assert broken.reason is Reason.R_BROKEN_CHAIN
    assert "upper" in words(missing.detail.lower()) and "absent" in missing.detail
    assert {"left", "right"} <= words(broken.detail)
    # Either numbering convention works if the jump names this step and its predecessor.
    (position,) = numbers(missing.detail)
    assert numbers(broken.detail) == {position - 1, position}


def test_a_lower_bound_that_the_lower_chain_does_not_add_up_to_is_rejected_for_its_weight() -> None:
    changed = replace(PHOTO_FINISH_K2, gap=Interval(2, 9))
    found = rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed)
    assert found.reason is Reason.R_CHAIN_WEIGHT
    # The chain adds up to -1, which proves gap >= 1; the certificate claims 2.
    assert {-1, 2} <= numbers(found.detail)


def test_a_scenario_without_a_clock_is_rejected_for_its_shape() -> None:
    changed = with_scenarios(PHOTO_FINISH_K2, lower=scenario({"left": 2}, {"A": 10003, "B": 10004}))
    found = rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed)
    assert found.reason is Reason.R_SCENARIO_SHAPE
    assert "right" in found.detail


def test_a_scenario_with_a_time_outside_an_observation_is_rejected_as_a_violation() -> None:
    # T(A) - C(left) = 9996 + 2 = 9998, below 10000 - 1. The gap changes too, but the violation comes first.
    early = scenario({"left": -2, "right": 0}, {"A": 9996, "B": 10006})
    changed = with_scenarios(PHOTO_FINISH_K2, upper=early)
    found = rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed)
    assert found.reason is Reason.R_SCENARIO_VIOLATION
    assert "o1" in found.detail
    assert {9998, 9999, 10001} <= numbers(found.detail)


def test_a_scenario_that_holds_but_reaches_the_other_bound_is_rejected_for_its_gap() -> None:
    changed = with_scenarios(PHOTO_FINISH_K2, lower=UPPER_SCENARIO_K2)
    found = rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed)
    assert found.reason is Reason.R_SCENARIO_GAP
    assert {9, 1} <= numbers(found.detail)
    assert "lower" in words(found.detail.lower())


def test_an_upper_chain_of_weight_11_needs_an_upper_scenario_of_gap_11() -> None:
    # The round trip along o1 weighs -9999 + 10001 = 2. The scenario still reaches only 9.
    prefix = (step("observation", "o1", "lower"), step("observation", "o1", "upper"))
    longer = with_chains(PHOTO_FINISH_K2, upper=prefix + UPPER_CHAIN_K2)
    changed = replace(longer, gap=Interval(1, 11))
    found = rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed)
    assert found.reason is Reason.R_SCENARIO_GAP
    assert {9, 11} <= numbers(found.detail)


def test_an_out_of_range_correction_of_a_clock_with_no_observations_is_a_violation() -> None:
    seen = [observation("a", "A", "p", 0, 0), observation("b", "B", "p", 1, 0)]
    race_ = race([clock("p", 0, 0), clock("q", 0, 0)], seen)
    valid = solved(race_)
    assert isinstance(valid, ProvenCertificate)
    changed = with_scenarios(valid, lower=scenario({"p": 0, "q": 1}, {"A": 0, "B": 1}))
    found = rejection(race_, valid, changed)
    assert found.reason is Reason.R_SCENARIO_VIOLATION
    assert "q" in found.detail
    assert "clock" in words(found.detail.lower())
    assert set(re.findall(r"'([^']*)'", found.detail)) == {"q"}


def test_a_missing_tie_scenario_where_a_tie_is_possible_is_rejected() -> None:
    changed = with_scenarios(PHOTO_FINISH_K3, tie=None)
    assert rejection(photo_finish(-3, 3), PHOTO_FINISH_K3, changed).reason is Reason.R_TIE


def test_a_verdict_that_does_not_follow_from_the_bounds_is_rejected() -> None:
    changed = replace(PHOTO_FINISH_K2, verdict=Verdict.A_OR_TIE)
    found = rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed)
    assert found.reason is Reason.R_VERDICT
    assert "A_PROVEN" in found.detail


def test_a_conflict_without_its_last_step_is_rejected_as_open() -> None:
    changed = ConflictCertificate(QUERY, CONFLICT_6_5[:2])
    found = rejection(photo_finish(10, 12), CONTRADICTION, changed)
    assert found.reason is Reason.R_OPEN_CYCLE
    # The first step starts at ZERO and the second ends at C(left).
    assert {"ZERO", "left"} <= words(found.detail)


def test_a_closed_conflict_through_a_loose_sync_is_rejected_for_its_weight() -> None:
    # s2 lower weighs 4 instead of -10, so the cycle adds up to 2 + 4 + 2 = 8.
    loose = photo_finish(10, 12)
    race_ = race(loose.clocks, loose.observations, [*loose.syncs, sync("s2", "left", "right", -4, 4)])
    changed = ConflictCertificate(QUERY, (CONFLICT_6_5[0], step("sync", "s2", "lower"), CONFLICT_6_5[2]))
    found = rejection(race_, CONTRADICTION, changed)
    assert found.reason is Reason.R_CYCLE_WEIGHT
    assert 8 in numbers(found.detail)


# More causes of each reason


@pytest.mark.parametrize(
    "changed_step",
    [
        pytest.param(step("observation", "o3", "lower"), id="unknown observation"),
        pytest.param(step("clock", "s1", "lower"), id="sync named as a clock"),
        pytest.param(step("sync", "left", "lower"), id="clock named as a sync"),
        pytest.param(step("observation", "A", "lower"), id="event named as an observation"),
        pytest.param(step("sync", "S1", "lower"), id="identifier in the wrong case"),
    ],
)
def test_a_step_that_names_no_measurement_of_its_kind_is_rejected_as_unknown(changed_step: Step) -> None:
    changed = with_chains(PHOTO_FINISH_K2, lower=(LOWER_CHAIN_K2[0], changed_step, LOWER_CHAIN_K2[2]))
    assert rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed).reason is Reason.R_UNKNOWN_STEP


def test_a_name_from_the_certificate_appears_in_the_detail_as_printable_ascii_cut_to_64_characters() -> None:
    # A control sequence that would colour a terminal, and a name far longer than any identifier.
    unknown = step("sync", "\u00e9\n\x1b[31m" + "x" * 100, "lower")
    changed = with_chains(PHOTO_FINISH_K2, lower=(LOWER_CHAIN_K2[0], unknown, LOWER_CHAIN_K2[2]))
    found = rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed)
    assert found.reason is Reason.R_UNKNOWN_STEP
    assert found.detail.isascii() and found.detail.isprintable()
    (shown,) = re.findall(r"'([^']*)'", found.detail)
    assert len(shown) == 64 and shown.endswith("...")
    assert shown.startswith("\\xe9\\n\\x1b[31mxxx")


@pytest.mark.parametrize("length", [40, 41, 64, 65])
def test_an_unknown_step_name_is_cut_only_beyond_64_characters(length: int) -> None:
    name = "z" * length
    changed = ConflictCertificate(QUERY, (step("clock", name, "lower"),))
    found = rejection(photo_finish(10, 12), CONTRADICTION, changed)
    assert found.reason is Reason.R_UNKNOWN_STEP
    (shown,) = re.findall(r"'([^']*)'", found.detail)
    assert shown == (name if length <= 64 else name[:61] + "...")


def test_a_sync_violation_distinguishes_clocks_that_differ_only_at_character_41() -> None:
    left, right = ("c" * 40 + letter + "z" * 23 for letter in "LR")
    race_ = race(
        [clock(left, -2, 2), clock(right, -2, 2)],
        [observation("o1", "A", left, 0, 0), observation("o2", "B", right, 0, 0)],
        [sync("s1", left, right, 0, 0)],
    )
    found = verify_scenario(race_, scenario({left: 0, right: 1}, {"A": 0, "B": 1}))
    assert found is not None and found.reason is Reason.R_SCENARIO_VIOLATION
    assert {left, right} <= words(found.detail)


def test_an_unknown_step_in_a_conflict_is_rejected_as_unknown() -> None:
    changed = ConflictCertificate(QUERY, (*CONFLICT_6_5[:2], step("clock", "middle", "lower")))
    found = rejection(photo_finish(10, 12), CONTRADICTION, changed)
    assert found.reason is Reason.R_UNKNOWN_STEP
    assert {"conflict", "middle"} <= words(found.detail.lower())


@pytest.mark.parametrize(
    ("lower", "upper"),
    [
        pytest.param((), UPPER_CHAIN_K2, id="empty lower chain"),
        pytest.param(LOWER_CHAIN_K2, (), id="empty upper chain"),
        pytest.param(UPPER_CHAIN_K2, LOWER_CHAIN_K2, id="chains exchanged"),
        pytest.param(LOWER_CHAIN_K2[:2], UPPER_CHAIN_K2, id="lower chain ends at a correction"),
        pytest.param(LOWER_CHAIN_K2, UPPER_CHAIN_K2[1:], id="upper chain starts at a correction"),
        pytest.param(LOWER_CHAIN_K2, (UPPER_CHAIN_K2[1], *UPPER_CHAIN_K2[::2]), id="steps out of order"),
        pytest.param(
            LOWER_CHAIN_K2,
            (step("observation", "o1", "upper"), *UPPER_CHAIN_K2[1:]),
            id="first step on the wrong side",
        ),
    ],
)
def test_a_chain_that_is_empty_or_does_not_lead_from_one_event_to_the_other_is_rejected_as_broken(
    lower: tuple[Step, ...], upper: tuple[Step, ...]
) -> None:
    changed = with_chains(PHOTO_FINISH_K2, lower=lower, upper=upper)
    assert rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed).reason is Reason.R_BROKEN_CHAIN


@pytest.mark.parametrize(
    ("only_step", "endpoints"),
    [
        (step("observation", "o2", "upper"), {"right", "A"}),
        (step("observation", "o1", "lower"), {"left", "B"}),
    ],
)
def test_a_one_step_chain_reports_the_wrong_endpoint_and_the_required_event(
    only_step: Step, endpoints: set[str]
) -> None:
    # The upper chain must start at T(A) and end at T(B). One observation can match only one end.
    changed = with_chains(PHOTO_FINISH_K2, upper=(only_step,))
    found = rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed)
    assert found.reason is Reason.R_BROKEN_CHAIN
    assert endpoints <= words(found.detail)


@pytest.mark.parametrize(
    "gap",
    [
        pytest.param(Interval(0, 9), id="lower bound below the chain"),
        pytest.param(Interval(1, 10), id="upper bound above the chain"),
        pytest.param(Interval(1, 8), id="upper bound below the chain"),
        pytest.param(Interval(-1, 9), id="lower bound negated"),
    ],
)
def test_a_bound_other_than_the_weight_of_its_chain_is_rejected_even_when_weaker(gap: Interval) -> None:
    changed = replace(PHOTO_FINISH_K2, gap=gap)
    assert rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed).reason is Reason.R_CHAIN_WEIGHT


@pytest.mark.parametrize(
    "changed_scenario",
    [
        pytest.param(
            scenario({"left": 2, "right": 0, "middle": 0}, {"A": 10003, "B": 10004}), id="extra clock"
        ),
        pytest.param(scenario({"left": 2, "right": 0}, {"A": 10003}), id="missing event"),
        pytest.param(scenario({"left": 2, "right": 0}, {"A": 10003, "B": 10004, "F": 0}), id="extra event"),
        pytest.param(
            scenario({"left": 2, "right": 0, "A": 10003}, {"B": 10004}), id="event among the clocks"
        ),
        pytest.param(scenario({}, {}), id="empty"),
    ],
)
def test_a_scenario_that_does_not_name_exactly_the_clocks_and_events_is_rejected_for_its_shape(
    changed_scenario: Scenario,
) -> None:
    changed = with_scenarios(PHOTO_FINISH_K2, upper=changed_scenario)
    assert rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed).reason is Reason.R_SCENARIO_SHAPE


def test_a_tie_scenario_of_the_wrong_shape_is_rejected_for_its_shape() -> None:
    race_ = photo_finish(-3, 3)
    valid = solved(race_)
    assert isinstance(valid, ProvenCertificate)
    changed = with_scenarios(valid, tie=scenario({"left": 0, "right": 0}, {"A": 10003}))
    assert rejection(race_, valid, changed).reason is Reason.R_SCENARIO_SHAPE


@pytest.mark.parametrize("witness", ["lower", "upper", "tie"])
@pytest.mark.parametrize(
    ("field", "extra", "kind"), [("times", "left", "event"), ("corrections", "A", "clock")]
)
def test_an_extra_name_from_the_other_list_identifies_the_scenario_and_kind(
    witness: str, field: str, extra: str, kind: str
) -> None:
    # A clock called left does not define an event called left. A time for A does not define a clock.
    original = getattr(PHOTO_FINISH_K3.scenarios, witness)
    values = {**getattr(original, field), extra: 0}
    changed = with_scenarios(PHOTO_FINISH_K3, **{witness: replace(original, **{field: values})})
    found = rejection(photo_finish(-3, 3), PHOTO_FINISH_K3, changed)
    assert found.reason is Reason.R_SCENARIO_SHAPE
    assert extra in words(found.detail)
    assert {witness, kind, field.removesuffix("s")} <= words(found.detail.lower())


@pytest.mark.parametrize(
    ("changed_scenario", "broken", "quantities"),
    [
        pytest.param(
            scenario({"left": 3, "right": 1}, {"A": 10004, "B": 10005}), "left", {"C", "left"}, id="clock"
        ),
        pytest.param(
            scenario({"left": 2, "right": -1}, {"A": 10003, "B": 10004}), "s1", {"right", "left"}, id="sync"
        ),
        pytest.param(
            scenario({"left": 2, "right": 0}, {"A": 10003, "B": 10007}),
            "o2",
            {"B", "right"},
            id="observation",
        ),
    ],
)
def test_a_scenario_that_breaks_a_measurement_is_rejected_as_a_violation(
    changed_scenario: Scenario, broken: str, quantities: set[str]
) -> None:
    changed = with_scenarios(PHOTO_FINISH_K2, lower=changed_scenario)
    found = rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed)
    assert found.reason is Reason.R_SCENARIO_VIOLATION
    assert broken in found.detail
    assert quantities <= words(found.detail)
    assert "lower" in words(found.detail.lower())


def test_a_tie_scenario_with_a_gap_other_than_0_is_rejected_for_its_gap() -> None:
    race_ = photo_finish(-3, 3)
    valid = solved(race_)
    assert isinstance(valid, ProvenCertificate)
    changed = with_scenarios(valid, tie=valid.scenarios.upper)
    assert rejection(race_, valid, changed).reason is Reason.R_SCENARIO_GAP


def test_a_tie_scenario_where_no_tie_is_possible_is_rejected() -> None:
    # A scenario of gap 0 cannot hold when the chains prove gap >= 1, so the tie scenario is rejected for what
    # is wrong with it before its presence is.
    tie = scenario({"left": 2, "right": -2}, {"A": 10003, "B": 10003})
    changed = with_scenarios(PHOTO_FINISH_K2, tie=tie)
    assert rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed).reason is Reason.R_SCENARIO_VIOLATION


@pytest.mark.parametrize(
    "verdict", [one for one in Verdict if one not in (Verdict.A_PROVEN, Verdict.INCONSISTENT)]
)
def test_every_other_verdict_for_the_bounds_of_section_6_1_is_rejected(verdict: Verdict) -> None:
    changed = replace(PHOTO_FINISH_K2, verdict=verdict)
    assert rejection(photo_finish(-2, 2), PHOTO_FINISH_K2, changed).reason is Reason.R_VERDICT


@pytest.mark.parametrize(
    ("sync_range", "verdict"),
    [
        pytest.param((-4, 4), Verdict.UNDECIDED, id="UNDECIDED"),
        pytest.param((-3, 3), Verdict.A_OR_TIE, id="A_OR_TIE"),
    ],
)
def test_a_verdict_claiming_a_win_for_bounds_that_reach_0_is_rejected(
    sync_range: tuple[int, int], verdict: Verdict
) -> None:
    race_ = photo_finish(*sync_range)
    valid = solved(race_)
    assert isinstance(valid, ProvenCertificate)
    assert valid.verdict is verdict
    changed = replace(valid, verdict=Verdict.A_PROVEN)
    assert rejection(race_, valid, changed).reason is Reason.R_VERDICT


def test_an_empty_conflict_is_rejected_as_open() -> None:
    changed = ConflictCertificate(QUERY, ())
    assert rejection(photo_finish(10, 12), CONTRADICTION, changed).reason is Reason.R_OPEN_CYCLE


def test_a_conflict_of_weight_0_is_rejected_for_its_weight() -> None:
    # With the range [4, 12] the conflict of section 6.5 adds up to 2 - 4 + 2 = 0, which is no contradiction.
    found = verify(photo_finish(4, 12), CONTRADICTION)
    assert found is not None
    assert found.reason is Reason.R_CYCLE_WEIGHT
    assert 0 in numbers(found.detail)


def test_a_conflict_for_a_consistent_race_is_rejected() -> None:
    found = verify(photo_finish(-2, 2), CONTRADICTION)
    assert found is not None
    assert found.reason is Reason.R_CYCLE_WEIGHT


# The order of section 5.4

# The upper scenario of section 5.2 with C(left) = 5, outside [-2, 2]. Its gap is still 9.
LEFT_CLOCK_TOO_LATE = scenario({"left": 5, "right": 0}, {"A": 9997, "B": 10006})


@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        pytest.param(
            replace(PHOTO_FINISH_K2, query=Query("B", "A"), chains=Chains((), ())),
            Reason.R_QUERY,
            id="query first",
        ),
        pytest.param(
            # The upper chain has an unknown step and the lower one is broken: all steps are looked up first.
            with_chains(PHOTO_FINISH_K2, lower=(), upper=(step("sync", "s9", "upper"),)),
            Reason.R_UNKNOWN_STEP,
            id="unknown step before broken chain",
        ),
        pytest.param(
            replace(with_chains(PHOTO_FINISH_K2, upper=UPPER_CHAIN_K2[:2]), gap=Interval(5, 9)),
            Reason.R_BROKEN_CHAIN,
            id="broken chain before weight",
        ),
        pytest.param(
            replace(with_scenarios(PHOTO_FINISH_K2, lower=scenario({}, {})), gap=Interval(1, 10)),
            Reason.R_CHAIN_WEIGHT,
            id="weight before scenario shape",
        ),
        pytest.param(
            with_scenarios(PHOTO_FINISH_K2, lower=UPPER_SCENARIO_K2, upper=scenario({"left": 0}, {})),
            Reason.R_SCENARIO_SHAPE,
            id="shape of the upper scenario before the gap of the lower one",
        ),
        pytest.param(
            replace(
                with_scenarios(PHOTO_FINISH_K2, upper=LEFT_CLOCK_TOO_LATE),
                verdict=Verdict.UNDECIDED,
            ),
            Reason.R_SCENARIO_VIOLATION,
            id="violation before verdict",
        ),
    ],
)
def test_a_certificate_with_several_faults_is_rejected_for_the_first_reason_in_the_table(
    changed: ProvenCertificate, reason: Reason
) -> None:
    found = verify(photo_finish(-2, 2), changed)
    assert found is not None
    assert found.reason is reason


@pytest.mark.parametrize(
    ("changed", "reason"),
    [
        pytest.param(
            with_scenarios(PHOTO_FINISH_K3, lower=PHOTO_FINISH_K3.scenarios.upper, tie=None),
            Reason.R_SCENARIO_GAP,
            id="gap before tie",
        ),
        pytest.param(
            replace(with_scenarios(PHOTO_FINISH_K3, tie=None), verdict=Verdict.A_PROVEN),
            Reason.R_TIE,
            id="tie before verdict",
        ),
    ],
)
def test_a_certificate_with_faults_late_in_the_table_is_rejected_for_the_first_of_them(
    changed: ProvenCertificate, reason: Reason
) -> None:
    found = verify(photo_finish(-3, 3), changed)
    assert found is not None
    assert found.reason is reason


def test_the_reasons_are_the_eleven_of_section_5_4_in_their_order() -> None:
    assert [reason.name for reason in Reason] == [
        "R_QUERY",
        "R_UNKNOWN_STEP",
        "R_BROKEN_CHAIN",
        "R_CHAIN_WEIGHT",
        "R_SCENARIO_SHAPE",
        "R_SCENARIO_VIOLATION",
        "R_SCENARIO_GAP",
        "R_TIE",
        "R_VERDICT",
        "R_OPEN_CYCLE",
        "R_CYCLE_WEIGHT",
    ]


# Size


def verified_within_1_second(race_: Race, certificate: Certificate) -> Rejection | None:
    started = time.perf_counter()
    found = verify(race_, certificate)
    assert time.perf_counter() - started < 1
    return found


@pytest.mark.parametrize("contradiction", [False, True], ids=["consistent", "contradictory"])
def test_the_certificates_of_the_races_at_the_limits_are_accepted_within_1_second(
    contradiction: bool,
) -> None:
    race_ = limit_race(contradiction)
    assert verified_within_1_second(race_, solved(race_)) is None


def test_a_chain_longer_than_a_certificate_file_can_hold_is_checked_within_1_second() -> None:
    # The shortest step, {"kind":"sync","id":"a","side":"upper"}, takes 39 bytes, so a certificate file
    # of 262 144 bytes holds fewer than 6 722 steps. With k = 0, going back and forth along s1 adds 0, so
    # the long chain still proves the upper bound 7.
    race_ = photo_finish(0, 0)
    valid = solved(race_)
    assert isinstance(valid, ProvenCertificate)
    back_and_forth = (step("sync", "s1", "upper"), step("sync", "s1", "lower")) * 4_999
    long_chain = (UPPER_CHAIN_K2[0], *back_and_forth, *UPPER_CHAIN_K2[1:])
    assert len(long_chain) == 10_001
    assert verified_within_1_second(race_, with_chains(valid, upper=long_chain)) is None
    found = verified_within_1_second(race_, with_chains(valid, upper=long_chain[:-1]))
    assert found is not None
    assert found.reason is Reason.R_BROKEN_CHAIN


# A scenario on its own, as the counterexample of a threshold is checked (section 7)


def test_a_scenario_on_its_own_that_satisfies_every_measurement_is_accepted() -> None:
    assert verify_scenario(photo_finish(-2, 2), LOWER_SCENARIO_K2) is None
    assert verify_scenario(photo_finish(-3, 3), TIED_SCENARIO_K3) is None


@pytest.mark.parametrize(
    "changed",
    [
        pytest.param(scenario({"left": 2}, {"A": 10003, "B": 10004}), id="clock missing"),
        pytest.param(scenario({"left": 2, "right": 0}, {"A": 10003}), id="event missing"),
        pytest.param(scenario({"left": 2, "right": 0, "far": 0}, {"A": 10003, "B": 10004}), id="extra clock"),
        pytest.param(
            scenario({"left": 2, "right": 0}, {"A": 10003, "B": 10004, "left": 0}), id="clock as event"
        ),
    ],
)
def test_a_scenario_on_its_own_that_does_not_name_exactly_the_clocks_and_events_is_rejected_for_its_shape(
    changed: Scenario,
) -> None:
    found = verify_scenario(photo_finish(-2, 2), changed)
    assert found is not None
    assert found.reason is Reason.R_SCENARIO_SHAPE


def test_a_scenario_on_its_own_that_breaks_the_sync_is_rejected_as_a_violation_with_its_numbers() -> None:
    # C(right) - C(left) = -1 - 2 = -3 lies outside the range [-2, 2] of s1; every other measurement holds.
    found = verify_scenario(photo_finish(-2, 2), TIED_SCENARIO_K3)
    assert found is not None
    assert found.reason is Reason.R_SCENARIO_VIOLATION
    assert {-3, -2, 2} <= numbers(found.detail)


def test_a_scenario_on_its_own_of_the_wrong_shape_is_rejected_for_its_shape_before_any_violation() -> None:
    # Without B the scenario cannot be evaluated, and C(left) = 9 breaks the clock left as well.
    found = verify_scenario(photo_finish(-2, 2), scenario({"left": 9, "right": 0}, {"A": 10003}))
    assert found is not None
    assert found.reason is Reason.R_SCENARIO_SHAPE


# Only the certificate types themselves


class ConflictClaimingA(ConflictCertificate):  # type: ignore[misc]
    """A conflict certificate that names another verdict than INCONSISTENT."""

    @property
    def verdict(self) -> Verdict:
        return Verdict.A_PROVEN


class DerivedBounds(ProvenCertificate):  # type: ignore[misc]
    """A certificate with bounds of a derived type, which could redefine whatever the verifier reads."""


@pytest.mark.parametrize(
    ("race_", "certificate"),
    [
        pytest.param(photo_finish(10, 12), ConflictClaimingA(QUERY, CONFLICT_6_5), id="conflict"),
        pytest.param(
            photo_finish(-2, 2),
            DerivedBounds(
                PHOTO_FINISH_K2.query,
                PHOTO_FINISH_K2.verdict,
                PHOTO_FINISH_K2.gap,
                PHOTO_FINISH_K2.chains,
                PHOTO_FINISH_K2.scenarios,
            ),
            id="bounds",
        ),
    ],
)
def test_a_subclass_of_a_certificate_is_refused_with_a_type_error_however_valid_its_content(
    race_: Race, certificate: Certificate
) -> None:
    with pytest.raises(TypeError):
        verify(race_, certificate)


@pytest.mark.parametrize("race_", [pytest.param(None, id="None"), pytest.param("race", id="text")])
def test_a_race_that_is_not_a_race_of_the_model_is_refused_with_a_type_error(race_: object) -> None:
    with pytest.raises(TypeError):
        verify(race_, PHOTO_FINISH_K2)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        verify_scenario(race_, LOWER_SCENARIO_K2)  # type: ignore[arg-type]


def test_a_scenario_on_its_own_that_is_not_a_scenario_of_the_model_is_refused_with_a_type_error() -> None:
    as_dictionary = {"corrections": {"left": 2, "right": 0}, "times": {"A": 10003, "B": 10004}}
    with pytest.raises(TypeError):
        verify_scenario(photo_finish(-2, 2), as_dictionary)  # type: ignore[arg-type]


# Each path is resolved once


class CountingTable(dict[object, object]):
    """The table of inequalities of the verifier, counting how often a step is looked up in it."""

    lookups = 0

    def get(self, key: object, default: object = None) -> object:
        CountingTable.lookups += 1
        return super().get(key, default)

    def __getitem__(self, key: object) -> object:
        CountingTable.lookups += 1
        return super().__getitem__(key)

    def __contains__(self, key: object) -> bool:
        CountingTable.lookups += 1
        return super().__contains__(key)


@pytest.mark.parametrize(
    ("race_", "certificate", "steps"),
    [
        pytest.param(photo_finish(-2, 2), PHOTO_FINISH_K2, 6, id="accepted chains"),
        pytest.param(photo_finish(-2, 2), replace(PHOTO_FINISH_K2, gap=Interval(1, 8)), 6, id="wrong weight"),
        pytest.param(photo_finish(10, 12), CONTRADICTION, 3, id="accepted conflict"),
        pytest.param(photo_finish(4, 12), CONTRADICTION, 3, id="conflict of weight 0"),
        pytest.param(
            photo_finish(10, 12),
            ConflictCertificate(QUERY, CONFLICT_6_5[1:]),
            2,
            id="open conflict",
        ),
    ],
)
def test_every_step_of_a_chain_or_a_conflict_is_looked_up_once_for_continuity_and_weight_together(
    monkeypatch: pytest.MonkeyPatch, race_: Race, certificate: Certificate, steps: int
) -> None:
    # Continuity and weight are judged on one sequence of inequalities, so they cannot judge different ones.
    build = verifier_module._inequalities
    monkeypatch.setattr(verifier_module, "_inequalities", lambda checked: CountingTable(build(checked)))
    CountingTable.lookups = 0
    verify(race_, certificate)
    assert CountingTable.lookups == steps


# Numbers of any size

# 5000 digits: Python refuses to write an integer of more than 4300 digits as text.
HUGE = 10**4999


def wide_race() -> Race:
    """One clock fixed at 0, A read at 0 and B at HUGE with an error of HUGE: the gap is [0, 2 * HUGE]."""
    seen = [observation("o1", "A", "c", 0, 0), observation("o2", "B", "c", HUGE, HUGE)]
    return race([clock("c", 0, 0)], seen)


def wide_certificate() -> ProvenCertificate:
    valid = solved(wide_race())
    assert isinstance(valid, ProvenCertificate)
    assert valid.gap == Interval(0, 2 * HUGE)
    return valid


def wide_clock() -> Race:
    """One clock with the correction [-HUGE, HUGE]: its two steps add up to 2 * HUGE."""
    seen = [observation("o1", "A", "c", 0, 0), observation("o2", "B", "c", 1, 0)]
    return race([clock("c", -HUGE, HUGE)], seen)


HUGE_UPPER_BOUND = replace(PHOTO_FINISH_K2, gap=Interval(1, HUGE))
HUGE_LOWER_BOUND = replace(PHOTO_FINISH_K2, gap=Interval(-HUGE, 9))
HUGE_CORRECTION = with_scenarios(
    PHOTO_FINISH_K2, lower=scenario({"left": -HUGE, "right": 0}, {"A": 10003, "B": 10004})
)
AROUND_THE_WIDE_CLOCK = ConflictCertificate(QUERY, (step("clock", "c", "upper"), step("clock", "c", "lower")))


@pytest.mark.parametrize(
    ("race_", "certificate", "reason"),
    [
        pytest.param(photo_finish(-2, 2), HUGE_UPPER_BOUND, Reason.R_CHAIN_WEIGHT, id="upper bound"),
        pytest.param(photo_finish(-2, 2), HUGE_LOWER_BOUND, Reason.R_CHAIN_WEIGHT, id="lower bound"),
        pytest.param(photo_finish(-2, 2), HUGE_CORRECTION, Reason.R_SCENARIO_VIOLATION, id="scenario value"),
        pytest.param(wide_clock(), AROUND_THE_WIDE_CLOCK, Reason.R_CYCLE_WEIGHT, id="conflict weight"),
        pytest.param(
            wide_race(),
            with_scenarios(wide_certificate(), lower=wide_certificate().scenarios.upper),
            Reason.R_SCENARIO_GAP,
            id="scenario gap",
        ),
        pytest.param(wide_race(), with_scenarios(wide_certificate(), tie=None), Reason.R_TIE, id="tie"),
        pytest.param(
            wide_race(),
            replace(wide_certificate(), verdict=Verdict.UNDECIDED),
            Reason.R_VERDICT,
            id="verdict",
        ),
    ],
)
def test_a_number_beyond_20_digits_appears_in_the_detail_as_its_sign_and_its_number_of_digits(
    race_: Race, certificate: Certificate, reason: Reason
) -> None:
    found = verify(race_, certificate)
    assert found is not None
    assert found.reason is reason
    assert found.detail.isascii() and found.detail.isprintable()
    assert len(found.detail) < 200
    assert re.search(r"\d{21}", found.detail) is None
    assert re.search(r"[+-]\D{0,3}5000\D", found.detail) is not None


@pytest.mark.parametrize("sign", [1, -1], ids=["positive", "negative"])
def test_a_number_of_20_digits_appears_in_full_and_one_of_21_digits_by_its_sign_and_number_of_digits(
    sign: int,
) -> None:
    twenty, twenty_one = 10**20 - 1, 10**20
    full = verify(photo_finish(-2, 2), replace(PHOTO_FINISH_K2, gap=Interval(1, sign * twenty)))
    assert full is not None
    assert sign * twenty in numbers(full.detail)
    cut = verify(photo_finish(-2, 2), replace(PHOTO_FINISH_K2, gap=Interval(1, sign * twenty_one)))
    assert cut is not None
    assert re.search(r"\d{21}", cut.detail) is None
    shown_sign = "+" if sign > 0 else "-"
    assert re.search(rf"\{shown_sign}\D{{0,3}}21\D", cut.detail) is not None
