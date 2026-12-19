"""The verifier on thousands of small races, judged by the oracle and never by the solver.

The solver only supplies valid certificates to start from. Whenever the verifier accepts a certificate that
was changed, made for another race, forged or drawn at random, the oracle in brute_force.py must confirm the
verdict and the gap that the certificate claims for the query of the race. Otherwise the verifier was fooled.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from itertools import product
from typing import Any, TypeVar

from hypothesis import given, settings
from hypothesis import strategies as st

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
from finishproof.domain.verifier import Reason, Rejection, verify

from ..domain.races import photo_finish
from ..strategies import RaceFile, race_files, race_from_file
from .brute_force import enumerate_race
from .test_audit_against_oracle import VERDICT_OF_OUTCOMES

T = TypeVar("T")
Draw = Callable[[st.SearchStrategy[Any]], Any]

# Identifiers that the random races use, in several roles, and one that they never use.
NAMES = ("A", "B", "F", "p", "q", "r", "o0", "o1", "o2", "s0", "s1", "zz")
DELTAS = st.integers(-3, 3).filter(bool)


def reproducible(examples: int) -> settings:
    return settings(derandomize=True, database=None, deadline=None, max_examples=examples)


def solved(race_: Race) -> Certificate:
    return certify(race_, solve(race_))


def confirmed(race_file: RaceFile, certificate: Certificate) -> bool:
    """Whether the oracle finds the verdict and the gap that the certificate claims for the query."""
    if certificate.query != Query(*race_file["query"]):
        return False
    answer = enumerate_race(race_file)
    if isinstance(certificate, ConflictCertificate):
        return not answer.consistent
    return (
        answer.consistent
        and certificate.verdict is VERDICT_OF_OUTCOMES[answer.outcomes]
        and (certificate.gap.lo, certificate.gap.hi) == (answer.lower, answer.upper)
    )


def assert_not_fooled(race_file: RaceFile, certificate: Certificate) -> Rejection | None:
    found = verify(race_from_file(race_file), certificate)
    if found is None:
        assert confirmed(race_file, certificate), certificate
    return found


# Acceptance

DRAWN = 1300
DISTINCT = 1000


def test_the_certificates_of_the_solver_for_1000_distinct_random_races_are_all_accepted() -> None:
    verdicts: dict[str, Verdict] = {}

    @reproducible(DRAWN)
    @given(race_files())
    def accept(race_file: RaceFile) -> None:
        race_ = race_from_file(race_file)
        certificate = solved(race_)
        assert verify(race_, certificate) is None
        verdicts[repr(race_file)] = certificate.verdict

    accept()
    assert len(verdicts) >= DISTINCT
    assert set(verdicts.values()) == set(Verdict)


# Certificates changed in one place


def other(draw: Draw, choices: Iterable[T], current: T) -> T:
    chosen: T = draw(st.sampled_from([one for one in choices if one != current]))
    return chosen


def paths(certificate: Certificate) -> dict[str, tuple[Step, ...]]:
    if isinstance(certificate, ConflictCertificate):
        return {"conflict": certificate.conflict}
    return {"lower": certificate.chains.lower, "upper": certificate.chains.upper}


def with_path(certificate: Certificate, name: str, steps: tuple[Step, ...]) -> Certificate:
    if isinstance(certificate, ConflictCertificate):
        return replace(certificate, conflict=steps)
    return replace(certificate, chains=replace(certificate.chains, **{name: steps}))


def scenarios(certificate: ProvenCertificate) -> dict[str, Scenario]:
    named = {"lower": certificate.scenarios.lower, "upper": certificate.scenarios.upper}
    if certificate.scenarios.tie is not None:
        named["tie"] = certificate.scenarios.tie
    return named


def with_scenario(certificate: ProvenCertificate, name: str, scenario: Scenario | None) -> ProvenCertificate:
    changed: dict[str, Any] = {name: scenario}
    return replace(certificate, scenarios=replace(certificate.scenarios, **changed))


def at(draw: Draw, steps: list[Step]) -> int:
    index: int = draw(st.integers(0, len(steps) - 1))
    return index


def change_kind(draw: Draw, steps: list[Step]) -> None:
    index = at(draw, steps)
    steps[index] = replace(steps[index], kind=other(draw, MeasurementKind, steps[index].kind))


def change_id(draw: Draw, steps: list[Step]) -> None:
    index = at(draw, steps)
    steps[index] = replace(steps[index], id=other(draw, NAMES, steps[index].id))


def flip_side(draw: Draw, steps: list[Step]) -> None:
    index = at(draw, steps)
    steps[index] = replace(steps[index], side=other(draw, Side, steps[index].side))


def drop_step(draw: Draw, steps: list[Step]) -> None:
    del steps[at(draw, steps)]


def repeat_step(draw: Draw, steps: list[Step]) -> None:
    index = at(draw, steps)
    steps.insert(index, steps[index])


def swap_steps(draw: Draw, steps: list[Step]) -> None:
    # Every chain and conflict has at least two steps: no single inequality leads from one event to another,
    # and none leads back to where it starts.
    first = at(draw, steps)
    second = other(draw, range(len(steps)), first)
    steps[first], steps[second] = steps[second], steps[first]


def change_bound(draw: Draw, certificate: ProvenCertificate) -> Certificate:
    lo, hi = certificate.gap.lo, certificate.gap.hi
    if draw(st.booleans()):
        return replace(certificate, gap=Interval(lo + draw(DELTAS), hi))
    return replace(certificate, gap=Interval(lo, hi + draw(DELTAS)))


def change_verdict(draw: Draw, certificate: Certificate) -> Certificate:
    verdict = other(draw, Verdict, certificate.verdict)
    if isinstance(certificate, ConflictCertificate):
        # Bounds "proven" by the conflict, with every clock and every event at 0.
        zero = Scenario(dict.fromkeys(NAMES, 0), dict.fromkeys(NAMES, 0))
        lo = draw(st.integers(-3, 3))
        return ProvenCertificate(
            query=certificate.query,
            verdict=verdict,
            gap=Interval(lo, lo + draw(st.integers(0, 3))),
            chains=Chains(certificate.conflict, certificate.conflict),
            scenarios=Scenarios(zero, zero, zero),
        )
    if verdict is Verdict.INCONSISTENT:
        # The lower chain followed by the upper one returns to where it starts.
        joined = certificate.chains.lower + certificate.chains.upper
        conflict = draw(st.sampled_from([joined, certificate.chains.lower]))
        return ConflictCertificate(certificate.query, conflict)
    return replace(certificate, verdict=verdict)


def changed_values(
    draw: Draw, certificate: ProvenCertificate, change: Callable[[dict[str, int]], None]
) -> Certificate:
    name, scenario = draw(st.sampled_from(sorted(scenarios(certificate).items())))
    corrections, times = dict(scenario.corrections), dict(scenario.times)
    change(draw(st.sampled_from([corrections, times])))
    return with_scenario(certificate, name, Scenario(corrections, times))


def change_number(draw: Draw, certificate: ProvenCertificate) -> Certificate:
    def add(values: dict[str, int]) -> None:
        values[draw(st.sampled_from(sorted(values)))] += draw(DELTAS)

    return changed_values(draw, certificate, add)


def remove_name(draw: Draw, certificate: ProvenCertificate) -> Certificate:
    def remove(values: dict[str, int]) -> None:
        del values[draw(st.sampled_from(sorted(values)))]

    return changed_values(draw, certificate, remove)


def change_tie(draw: Draw, certificate: ProvenCertificate) -> Certificate:
    choices = [None, certificate.scenarios.lower, certificate.scenarios.upper]
    return with_scenario(certificate, "tie", other(draw, choices, certificate.scenarios.tie))


def change_query(draw: Draw, certificate: Certificate) -> Certificate:
    first, second = certificate.query.first, certificate.query.second
    queries = [
        Query(second, first),
        Query(other(draw, NAMES, first), second),
        Query(first, other(draw, NAMES, second)),
    ]
    return replace(certificate, query=draw(st.sampled_from(queries)))


STEP_CHANGES = {
    "step kind": change_kind,
    "step id": change_id,
    "step side": flip_side,
    "dropped step": drop_step,
    "repeated step": repeat_step,
    "swapped steps": swap_steps,
}
PROVEN_CHANGES = {
    "bound": change_bound,
    "scenario number": change_number,
    "removed clock or event": remove_name,
    "tie scenario": change_tie,
}
ANY_CHANGES = {"verdict": change_verdict, "query": change_query}
CHANGES = sorted([*STEP_CHANGES, *PROVEN_CHANGES, *ANY_CHANGES])


@st.composite
def changed(draw: st.DrawFn, certificate: Certificate) -> tuple[str, Certificate]:
    """One change, named, in one place of the certificate."""
    applicable = [*STEP_CHANGES, *ANY_CHANGES]
    if isinstance(certificate, ProvenCertificate):
        applicable += PROVEN_CHANGES
    change = draw(st.sampled_from(sorted(applicable)))
    if change in STEP_CHANGES:
        name = draw(st.sampled_from(sorted(paths(certificate))))
        steps = list(paths(certificate)[name])
        STEP_CHANGES[change](draw, steps)
        return change, with_path(certificate, name, tuple(steps))
    if change in ANY_CHANGES:
        return change, ANY_CHANGES[change](draw, certificate)
    assert isinstance(certificate, ProvenCertificate)
    return change, PROVEN_CHANGES[change](draw, certificate)


def test_a_certificate_changed_in_one_place_is_rejected_unless_the_oracle_confirms_it() -> None:
    rejected: Counter[str] = Counter()
    accepted: Counter[str] = Counter()

    @reproducible(1500)
    @given(st.data())
    def change_one_place(data: st.DataObject) -> None:
        race_file = data.draw(race_files())
        change, certificate = data.draw(changed(solved(race_from_file(race_file))))
        found = assert_not_fooled(race_file, certificate)
        (accepted if found is None else rejected)[change] += 1

    change_one_place()
    # Every kind of change was made often and broke the proof often. Some changes keep a proof: swapping the
    # two steps of a conflict of two steps only starts it elsewhere.
    assert sorted(rejected) == CHANGES
    assert min(rejected[change] for change in CHANGES) >= 20, (rejected, accepted)


# Another race

NUMBERS = {"clocks": ("correction",), "observations": ("reading", "error"), "sync": ("range",)}


@st.composite
def nudged(draw: st.DrawFn, race_file: RaceFile) -> RaceFile:
    """The race with one number of one measurement moved by 1 to 3, intervals and errors kept valid."""
    name = draw(st.sampled_from([name for name in NUMBERS if race_file[name]]))
    items = [dict(item) for item in race_file[name]]
    item = draw(st.sampled_from(items))
    field = draw(st.sampled_from(NUMBERS[name]))
    delta = draw(DELTAS)
    if field in ("correction", "range"):
        lo, hi = item[field]
        item[field] = [min(lo + delta, hi), hi] if draw(st.booleans()) else [lo, max(hi + delta, lo)]
    elif field == "error":
        item[field] = max(item[field] + delta, 0)
    else:
        item[field] += delta
    return {**race_file, name: items}


def test_a_certificate_checked_against_another_race_is_accepted_only_where_the_oracle_confirms_it() -> None:
    accepted: Counter[bool] = Counter()

    @reproducible(600)
    @given(st.data())
    def check_against_another(data: st.DataObject) -> None:
        race_file = data.draw(race_files())
        another = data.draw(st.one_of(race_files(), nudged(race_file)))
        certificate = solved(race_from_file(race_file))
        accepted[assert_not_fooled(another, certificate) is None] += 1

    check_against_another()
    # Both happen: a nudged race often keeps the answer, and another race usually does not.
    assert accepted[True] > 0 and accepted[False] > 0


# Forged verdicts


def flipped(steps: tuple[Step, ...]) -> tuple[Step, ...]:
    """The steps in reverse order, each on its other side: the same nodes walked backwards."""
    other_side = {Side.UPPER: Side.LOWER, Side.LOWER: Side.UPPER}
    return tuple(replace(one, side=other_side[one.side]) for one in steps[::-1])


def donors_of(race_: Race) -> list[ProvenCertificate]:
    """The certificate of the race, then those of the race with one sync limited to [-k, k] for small k:
    proofs that name the same steps as the race, some of them proofs of a win."""
    races = [race_, *(race_.with_sync_limit(one.id, k) for one in race_.syncs for k in (0, 1, 2))]
    return [one for one in map(solved, races) if isinstance(one, ProvenCertificate)]


def scenarios_of(donors: list[ProvenCertificate]) -> list[Scenario]:
    found = [one for donor in donors for one in scenarios(donor).values()]
    return list({(tuple(one.corrections.items()), tuple(one.times.items())): one for one in found}.values())


def forgeries(donors: list[ProvenCertificate], scenario_pool: list[Scenario]) -> Iterator[ProvenCertificate]:
    """Certificates claiming A_PROVEN, made of the parts of the donors in every combination: their bounds in
    either role and negated, their chains in either role and walked backwards, and the scenarios of the pool
    in every role, the tie scenario also left out.

    A gap whose lower bound is not positive can only fail the verdict table, so of those only the true gap of
    the race is tried."""
    # Lists made from dictionaries rather than sets keep the combinations in the same order on every run.
    found = [chain for donor in donors for chain in (donor.chains.lower, donor.chains.upper)]
    chains = list(dict.fromkeys(found + [flipped(chain) for chain in found]))
    bounds = sorted({bound for one in donors for bound in (one.gap.lo, one.gap.hi, -one.gap.lo, -one.gap.hi)})
    positive = [Interval(lo, hi) for lo, hi in product([0, 1, *bounds], repeat=2) if 0 < lo <= hi]
    gaps = [donors[0].gap, *positive]
    ties: list[Scenario | None] = [None, *scenario_pool]
    every = product(gaps, chains, chains, scenario_pool, scenario_pool, ties)
    for gap, lower_chain, upper_chain, lower, upper, tie in every:
        chains_, scenarios_ = Chains(lower_chain, upper_chain), Scenarios(lower, upper, tie)
        yield ProvenCertificate(donors[0].query, Verdict.A_PROVEN, gap, chains_, scenarios_)


def test_no_combination_of_valid_parts_proves_a_for_the_undecided_photo_finish() -> None:
    race_ = photo_finish(-4, 4)
    donors = donors_of(race_)
    assert donors[0].verdict is Verdict.UNDECIDED
    assert {donor.verdict for donor in donors[1:]} == {Verdict.A_PROVEN}
    tried = 0
    for forged in forgeries(donors, scenarios_of(donors)):
        assert verify(race_, forged) is not None, forged
        tried += 1
    assert tried > 50_000


def test_no_combination_of_valid_parts_proves_a_for_random_races_that_the_oracle_calls_undecided() -> None:
    undecided = 0

    @reproducible(200)
    @given(race_files())
    def forge(race_file: RaceFile) -> None:
        nonlocal undecided
        if VERDICT_OF_OUTCOMES[enumerate_race(race_file).outcomes] is not Verdict.UNDECIDED:
            return
        undecided += 1
        race_ = race_from_file(race_file)
        donors = donors_of(race_)
        # Only the scenarios of the race itself: those of the donors multiply the combinations without adding
        # a kind of forgery that the photo finish above does not try.
        for forged in forgeries(donors, scenarios_of(donors[:1])):
            assert verify(race_, forged) is not None, forged

    forge()
    assert undecided >= 20


# Anything at all


def mostly(valid: list[T], drawn: st.SearchStrategy[T]) -> st.SearchStrategy[T]:
    """One of the valid parts three times out of four, a drawn one otherwise, so that a certificate with
    drawn parts often gets past the first checks to the later ones."""
    if not valid:
        return drawn
    return st.integers(0, 3).flatmap(lambda choice: drawn if choice == 0 else st.sampled_from(valid))


def drawn_certificates(valid: Certificate) -> st.SearchStrategy[Certificate]:
    """Certificates of any content, each part either the same part of a valid certificate or drawn at
    random: steps, names and numbers of the race or not, numbers of any size, and names that no race file may
    contain."""
    names = st.one_of(st.sampled_from(NAMES), st.text(max_size=60))
    step = st.builds(Step, st.sampled_from(MeasurementKind), names, st.sampled_from(Side))
    steps = st.lists(step, max_size=6)
    numbers = st.one_of(st.integers(-5, 5), st.integers())
    values = st.dictionaries(names, numbers, max_size=5)
    scenario = st.builds(Scenario, values, values)
    query = mostly([valid.query], st.builds(Query, names, names))
    if isinstance(valid, ConflictCertificate):
        return st.builds(ConflictCertificate, query, mostly([valid.conflict], steps.map(tuple)))
    verdicts = [one for one in Verdict if one is not Verdict.INCONSISTENT]
    return st.builds(
        ProvenCertificate,
        query=query,
        verdict=mostly([valid.verdict], st.sampled_from(verdicts)),
        gap=mostly([valid.gap], st.builds(Interval, numbers, numbers)),
        chains=st.builds(
            Chains,
            mostly([valid.chains.lower], steps.map(tuple)),
            mostly([valid.chains.upper], steps.map(tuple)),
        ),
        scenarios=st.builds(
            Scenarios,
            mostly([valid.scenarios.lower], scenario),
            mostly([valid.scenarios.upper], scenario),
            mostly([valid.scenarios.tie], st.one_of(st.none(), scenario)),
        ),
    )


def test_the_verifier_never_raises_and_answers_in_one_line_of_ascii_whatever_the_certificate_holds() -> None:
    reasons: Counter[Reason] = Counter()

    # Hypothesis mixes literals of the program's own modules into what it draws, so these certificates
    # change whenever a module is added; 500 of them did not always reach eight reasons, 1000 do.
    @reproducible(1000)
    @given(st.data())
    def anything(data: st.DataObject) -> None:
        race_file = data.draw(race_files())
        certificate = data.draw(drawn_certificates(solved(race_from_file(race_file))))
        found = assert_not_fooled(race_file, certificate)
        if found is not None:
            assert found.detail.isascii() and found.detail.isprintable()
            reasons[found.reason] += 1

    anything()
    # Drawn parts reach most of the checks, not only the first ones.
    assert len(reasons) >= 8, reasons
