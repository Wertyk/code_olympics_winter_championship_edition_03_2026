"""The certificate types of SPEC.md sections 5.2 and 5.3, and the certificates that `certify` builds.

Verdicts, gaps and chains are expected as section 6 lists them. Chains and scenarios are checked with
tests/evidence.py, which follows the tables of section 5.1 and the inequalities of section 2.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

from finishproof.domain.certificate import Chains, ConflictCertificate, ProvenCertificate, Scenarios
from finishproof.domain.certify import certify
from finishproof.domain.model import Interval, MeasurementKind, Query, Race, Scenario, Side, Step, Verdict
from finishproof.domain.solver import solve

from ..evidence import T, assert_evidence, closed_weight, ends_and_weight
from .races import clock, observation, photo_finish, race

CLOCK, OBSERVATION, SYNC = MeasurementKind.CLOCK, MeasurementKind.OBSERVATION, MeasurementKind.SYNC
UPPER, LOWER = Side.UPPER, Side.LOWER
ROOT = Path(__file__).resolve().parents[2]

# A certificate with every field filled, for the tests of the types.
SCENARIO = Scenario({"left": 2, "right": 0}, {"A": 10003, "B": 10004})
CHAIN = (Step(OBSERVATION, "o1", LOWER), Step(SYNC, "s1", UPPER), Step(OBSERVATION, "o2", UPPER))


def certificate_of(race_: Race) -> ProvenCertificate | ConflictCertificate:
    certificate = certify(race_, solve(race_))
    assert_evidence(race_, certificate)
    return certificate


def proven(race_: Race) -> ProvenCertificate:
    certificate = certificate_of(race_)
    assert isinstance(certificate, ProvenCertificate)
    return certificate


# Section 6.1


def test_the_certificate_for_k_2_proves_a_by_the_chains_of_section_6_1() -> None:
    race_ = photo_finish(-2, 2)
    certificate = proven(race_)
    assert certificate.query == Query("A", "B")
    assert certificate.verdict is Verdict.A_PROVEN
    assert certificate.gap == Interval(1, 9)
    assert ends_and_weight(race_, certificate.chains.lower) == (T("B"), T("A"), -1)
    assert ends_and_weight(race_, certificate.chains.upper) == (T("A"), T("B"), 9)
    assert certificate.chains.lower == (
        Step(OBSERVATION, "o2", LOWER),
        Step(SYNC, "s1", LOWER),
        Step(OBSERVATION, "o1", UPPER),
    )
    assert certificate.chains.upper == (
        Step(OBSERVATION, "o1", LOWER),
        Step(SYNC, "s1", UPPER),
        Step(OBSERVATION, "o2", UPPER),
    )
    assert certificate.scenarios.tie is None


def test_the_certificate_for_k_4_is_undecided_and_has_a_tie_scenario() -> None:
    race_ = photo_finish(-4, 4)
    certificate = proven(race_)
    assert certificate.verdict is Verdict.UNDECIDED
    assert certificate.gap == Interval(-1, 11)
    assert ends_and_weight(race_, certificate.chains.lower) == (T("B"), T("A"), 1)
    assert ends_and_weight(race_, certificate.chains.upper) == (T("A"), T("B"), 11)
    assert certificate.scenarios.tie is not None


def test_the_certificate_for_k_2_with_the_query_swapped_proves_b() -> None:
    race_ = replace(photo_finish(-2, 2), query=Query("B", "A"))
    certificate = proven(race_)
    assert certificate.query == Query("B", "A")
    assert certificate.verdict is Verdict.B_PROVEN
    assert certificate.gap == Interval(-9, -1)
    assert ends_and_weight(race_, certificate.chains.lower) == (T("A"), T("B"), 9)
    assert ends_and_weight(race_, certificate.chains.upper) == (T("B"), T("A"), -1)
    assert certificate.scenarios.tie is None


# Section 6.3


def test_the_certificate_of_the_exact_tie_proves_a_tie_with_chains_of_weight_0() -> None:
    exact_tie = race(
        [clock("c", -5, 5)], [observation("o1", "A", "c", 10000, 0), observation("o2", "B", "c", 10000, 0)]
    )
    certificate = proven(exact_tie)
    assert certificate.verdict is Verdict.TIE_PROVEN
    assert certificate.gap == Interval(0, 0)
    assert ends_and_weight(exact_tie, certificate.chains.lower) == (T("B"), T("A"), 0)
    assert ends_and_weight(exact_tie, certificate.chains.upper) == (T("A"), T("B"), 0)
    assert certificate.scenarios.tie is not None


# Section 6.5


def test_the_certificate_of_the_contradiction_is_a_conflict_of_weight_minus_6() -> None:
    race_ = photo_finish(10, 12)
    certificate = certificate_of(race_)
    assert isinstance(certificate, ConflictCertificate)
    assert certificate.verdict is Verdict.INCONSISTENT
    assert certificate.query == Query("A", "B")
    assert closed_weight(race_, certificate.conflict) == -6
    # Every other closed path of this race weighs at least 0, so the conflict is the one of section 6.5.
    assert Counter(certificate.conflict) == Counter(
        [Step(CLOCK, "right", UPPER), Step(SYNC, "s1", LOWER), Step(CLOCK, "left", LOWER)]
    )


# The types


def test_a_conflict_certificate_always_has_the_verdict_inconsistent() -> None:
    assert ConflictCertificate(Query("A", "B"), CHAIN).verdict is Verdict.INCONSISTENT
    assert ConflictCertificate(Query("A", "B"), ()).verdict is Verdict.INCONSISTENT


def test_a_certificate_with_bounds_cannot_have_the_verdict_inconsistent() -> None:
    # Section 5.3: the verdict decides which variant applies, so bounds and INCONSISTENT have no shape.
    with pytest.raises(ValueError):
        ProvenCertificate(
            Query("A", "B"),
            Verdict.INCONSISTENT,
            Interval(1, 9),
            Chains(CHAIN, CHAIN),
            Scenarios(SCENARIO, SCENARIO, None),
        )


def test_a_forged_certificate_with_wrong_content_can_be_represented() -> None:
    # Rejecting wrong content is the work of the verifier, which can only do it if the content reaches it.
    forged = ProvenCertificate(
        Query("A", "A"),
        Verdict.B_PROVEN,
        Interval(9, -9),
        Chains((), (Step(CLOCK, "nowhere", UPPER),)),
        Scenarios(Scenario({}, {}), Scenario({"x": 1}, {"A": 2, "Z": 3}), SCENARIO),
    )
    assert forged.gap == Interval(9, -9)
    assert forged.chains.lower == ()
    assert forged.scenarios.lower == Scenario({}, {})
    assert ConflictCertificate(Query("B", "B"), ()).conflict == ()


def test_chains_and_conflicts_given_as_lists_are_kept_as_tuples() -> None:
    steps = list(CHAIN)
    chains = Chains(steps, steps)  # type: ignore[arg-type]
    conflict = ConflictCertificate(Query("A", "B"), steps)  # type: ignore[arg-type]
    steps.clear()
    assert chains.lower == chains.upper == CHAIN
    assert conflict.conflict == CHAIN


def test_a_certificate_cannot_be_changed() -> None:
    certificate = proven(photo_finish(-2, 2))
    with pytest.raises(FrozenInstanceError):
        certificate.verdict = Verdict.B_PROVEN  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        certificate.chains.lower = ()  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        certificate.scenarios.tie = SCENARIO  # type: ignore[misc]
    with pytest.raises(TypeError):
        certificate.scenarios.lower.times["B"] = 0  # type: ignore[index]


def test_the_certificate_types_load_none_of_the_modules_the_verifier_must_not_reach() -> None:
    # The verifier will read certificates, so their module must stay apart from the solver side.
    child = (
        "import sys, finishproof.domain.certificate\n"
        "print(' '.join(sorted(name for name in sys.modules if name.startswith('finishproof'))))\n"
    )
    environment = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    completed = subprocess.run(
        [sys.executable, "-c", child], cwd=ROOT, env=environment, capture_output=True, text=True, check=False
    )
    assert completed.returncode == 0, completed.stderr
    loaded = completed.stdout.split()
    assert "finishproof.domain.certificate" in loaded
    forbidden = {"solver", "constraints", "verdict", "threshold", "certify"}
    assert [name for name in loaded if forbidden & set(name.split("."))] == []


# Plain data only, as in the model: a part of another type could answer comparisons as it likes.


def refused(kind: Callable[..., object], *values: object) -> None:
    with pytest.raises(TypeError):
        kind(*values)


def test_chains_and_conflicts_take_only_steps_of_the_model() -> None:
    as_words = {"kind": "sync", "id": "s1", "side": "upper"}
    refused(Chains, (*CHAIN, as_words), CHAIN)
    refused(Chains, CHAIN, (None,))
    refused(ConflictCertificate, Query("A", "B"), (as_words,))


def test_the_scenarios_of_a_certificate_take_only_scenarios_and_a_missing_tie() -> None:
    as_dictionary = {"corrections": {"left": 2, "right": 0}, "times": {"A": 10003, "B": 10004}}
    refused(Scenarios, as_dictionary, SCENARIO, None)
    refused(Scenarios, SCENARIO, as_dictionary, None)
    refused(Scenarios, SCENARIO, SCENARIO, as_dictionary)
    assert Scenarios(SCENARIO, SCENARIO, None).tie is None


@pytest.mark.parametrize(
    "position",
    [
        pytest.param(0, id="query as a tuple"),
        pytest.param(1, id="verdict as its word"),
        pytest.param(2, id="gap as a tuple"),
        pytest.param(3, id="chains as a tuple"),
        pytest.param(4, id="scenarios as a tuple"),
    ],
)
def test_a_certificate_with_bounds_takes_only_parts_of_their_own_types(position: int) -> None:
    parts: list[object] = [
        Query("A", "B"),
        Verdict.A_PROVEN,
        Interval(1, 9),
        Chains(CHAIN, CHAIN),
        Scenarios(SCENARIO, SCENARIO, None),
    ]
    ProvenCertificate(*parts)  # type: ignore[arg-type]
    plain = [("A", "B"), "A_PROVEN", (1, 9), (CHAIN, CHAIN), (SCENARIO, SCENARIO, None)]
    parts[position] = plain[position]
    refused(ProvenCertificate, *parts)


def test_a_conflict_certificate_takes_only_a_query_of_the_model() -> None:
    refused(ConflictCertificate, ("A", "B"), CHAIN)


def test_the_certificate_types_are_marked_final() -> None:
    for kind in (Chains, Scenarios, ProvenCertificate, ConflictCertificate):
        assert getattr(kind, "__final__", False) is True, kind.__name__
