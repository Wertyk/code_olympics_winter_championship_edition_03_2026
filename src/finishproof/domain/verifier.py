"""The verifier of SPEC.md section 5.4: it accepts a certificate only if the certificate proves its verdict.

Why acceptance implies that the verdict is true:

- Chains. Every step is one inequality of a measurement of this race, and when each step starts where the
  previous one ended their sum cancels every node in between, so an accepted upper chain proves
  T(B) - T(A) <= upper and an accepted lower chain proves T(A) - T(B) <= -lower in every scenario.
- Scenarios. Each accepted scenario gives every clock and every event a whole number and satisfies every
  measurement as section 2 writes it, so it is a scenario of the race; the two that reach the bounds show that
  `lower` and `upper` are exactly the smallest and the largest gap, and the race is consistent.
- Verdict. With the bounds exact, the verdict is accepted only if it is the row of the table of section 4 that
  those bounds select, and the tie scenario is present exactly when that table allows a tie.
- Conflict. Around an accepted conflict every node cancels and the inequalities add up to 0 <= w with w
  negative, so no scenario satisfies all of its measurements and the race is inconsistent.

The verifier reads only the race and the certificate. It derives the inequalities itself and shares no code
with the solver, so a mistake there cannot make it accept a wrong answer. It never raises: whatever chains,
names and numbers a certificate holds, the answer is a rejection or None.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum

from finishproof.domain.certificate import Certificate, ConflictCertificate, ProvenCertificate
from finishproof.domain.model import MeasurementKind, Race, Scenario, Side, Step, Verdict


class Reason(Enum):
    """The reasons of section 5.4, in the order in which they are checked."""

    R_QUERY = "R_QUERY"
    R_UNKNOWN_STEP = "R_UNKNOWN_STEP"
    R_BROKEN_CHAIN = "R_BROKEN_CHAIN"
    R_CHAIN_WEIGHT = "R_CHAIN_WEIGHT"
    R_SCENARIO_SHAPE = "R_SCENARIO_SHAPE"
    R_SCENARIO_VIOLATION = "R_SCENARIO_VIOLATION"
    R_SCENARIO_GAP = "R_SCENARIO_GAP"
    R_TIE = "R_TIE"
    R_VERDICT = "R_VERDICT"
    R_OPEN_CYCLE = "R_OPEN_CYCLE"
    R_CYCLE_WEIGHT = "R_CYCLE_WEIGHT"


@dataclass(frozen=True, slots=True)
class Rejection:
    """Why a certificate does not prove its verdict. `detail` is one sentence with the numbers or names that
    show it; names taken from the input are quoted in printable ASCII and cut to 40 characters."""

    reason: Reason
    detail: str


def verify(race: Race, certificate: Certificate) -> Rejection | None:
    """The first reason of section 5.4 that applies to the certificate, or None if it proves its verdict."""
    # The checks are lazy, so a later one runs only once every earlier one has passed and may rely on them:
    # weights are added only for known steps, and only scenarios of the right shape are evaluated.
    return next(_rejections(race, certificate), None)


def verify_scenario(race: Race, scenario: Scenario) -> Rejection | None:
    """R_SCENARIO_SHAPE or R_SCENARIO_VIOLATION if the scenario is not a scenario of the race, or None.

    A single scenario proves no bound, but it proves that the race allows what happens in it, as the
    counterexample of a threshold does (SPEC.md section 7).
    """
    return next(_single_scenario_rejections(race, scenario), None)


def _single_scenario_rejections(race: Race, scenario: Scenario) -> Iterator[Rejection]:
    # Lazy like the certificate checks: values are looked up only once the shape is known to be right.
    yield from _scenario_shape(race, "scenario", scenario)
    yield from _scenario_violation(race, "scenario", scenario)


def _rejections(race: Race, certificate: Certificate) -> Iterator[Rejection]:
    if certificate.query != race.query:
        yield Rejection(
            Reason.R_QUERY,
            f"The certificate answers the query {_shown(certificate.query.first)}, "
            f"{_shown(certificate.query.second)}, but the race asks {_shown(race.query.first)}, "
            f"{_shown(race.query.second)}.",
        )
    table = _inequalities(race)
    if isinstance(certificate, ConflictCertificate):
        conflict = _Path("conflict", certificate.conflict)
        yield from _unknown_steps(table, (conflict,))
        yield from _open_cycle(table, conflict)
        yield from _cycle_weight(table, conflict)
    else:
        yield from _proven_rejections(race, table, certificate)


# The inequalities of the steps, from the tables of section 5.1.
#
# constraints.py derives the same inequalities for the solver. They are written again here on purpose: if
# both used one derivation, a mistake in it would make the verifier accept exactly what the solver got wrong.


class _Quantity(Enum):
    ZERO = "ZERO"
    CORRECTION = "C"
    TIME = "T"


# A clock and an event of the same name are different nodes, so the kind of quantity is part of the node.
_Node = tuple[_Quantity, str]
_ZERO: _Node = (_Quantity.ZERO, "")


def _correction(clock: str) -> _Node:
    return (_Quantity.CORRECTION, clock)


def _time(event: str) -> _Node:
    return (_Quantity.TIME, event)


@dataclass(frozen=True, slots=True)
class _Inequality:
    """value(end) - value(start) <= weight."""

    start: _Node
    end: _Node
    weight: int


_Table = Mapping[tuple[MeasurementKind, str, Side], _Inequality]


def _inequalities(race: Race) -> _Table:
    table: dict[tuple[MeasurementKind, str, Side], _Inequality] = {}
    for clock in race.clocks:
        lo, hi = clock.correction.lo, clock.correction.hi
        _add(table, MeasurementKind.CLOCK, clock.id, _ZERO, _correction(clock.id), lo, hi)
    for seen in race.observations:
        lo, hi = seen.reading - seen.error, seen.reading + seen.error
        _add(table, MeasurementKind.OBSERVATION, seen.id, _correction(seen.clock), _time(seen.event), lo, hi)
    for sync in race.syncs:
        x, y = _correction(sync.source), _correction(sync.target)
        _add(table, MeasurementKind.SYNC, sync.id, x, y, sync.range.lo, sync.range.hi)
    return table


def _add(
    table: dict[tuple[MeasurementKind, str, Side], _Inequality],
    kind: MeasurementKind,
    id_: str,
    x: _Node,
    y: _Node,
    lo: int,
    hi: int,
) -> None:
    """The two steps of lo <= y - x <= hi: upper is y - x <= hi, lower is x - y <= -lo."""
    table[(kind, id_, Side.UPPER)] = _Inequality(x, y, hi)
    table[(kind, id_, Side.LOWER)] = _Inequality(y, x, -lo)


def _inequality(table: _Table, step: Step) -> _Inequality | None:
    return table.get((step.kind, step.id, step.side))


# Chains and conflicts


@dataclass(frozen=True, slots=True)
class _Path:
    """A chain or a conflict, under the name that a detail calls it."""

    name: str
    steps: tuple[Step, ...]


def _unknown_steps(table: _Table, paths: Sequence[_Path]) -> Iterator[Rejection]:
    for path in paths:
        for position, step in enumerate(path.steps, start=1):
            if _inequality(table, step) is None:
                yield Rejection(
                    Reason.R_UNKNOWN_STEP,
                    f"Step {position} of the {path.name} names {step.kind.value} {_shown(step.id)}, "
                    "which the race does not have.",
                )


def _known(table: _Table, path: _Path) -> list[_Inequality]:
    """The inequalities of the steps of a path whose steps are all known."""
    return [table[(step.kind, step.id, step.side)] for step in path.steps]


def _jump(path: _Path, inequalities: Sequence[_Inequality]) -> str | None:
    """Where a step does not start where the previous one ended, if anywhere."""
    for position in range(1, len(inequalities)):
        ended, starts = inequalities[position - 1].end, inequalities[position].start
        if starts != ended:
            return (
                f"Step {position + 1} of the {path.name} starts at {_node(starts)}, "
                f"but step {position} ends at {_node(ended)}."
            )
    return None


def _weight(inequalities: Sequence[_Inequality]) -> int:
    return sum(inequality.weight for inequality in inequalities)


def _open_cycle(table: _Table, conflict: _Path) -> Iterator[Rejection]:
    inequalities = _known(table, conflict)
    if not inequalities:
        yield Rejection(Reason.R_OPEN_CYCLE, "The conflict is empty.")
        return
    jump = _jump(conflict, inequalities)
    if jump is not None:
        yield Rejection(Reason.R_OPEN_CYCLE, jump)
    start, end = inequalities[0].start, inequalities[-1].end
    if end != start:
        yield Rejection(
            Reason.R_OPEN_CYCLE,
            f"The conflict ends at {_node(end)} and does not return to {_node(start)}, where it starts.",
        )


def _cycle_weight(table: _Table, conflict: _Path) -> Iterator[Rejection]:
    weight = _weight(_known(table, conflict))
    if weight >= 0:
        yield Rejection(Reason.R_CYCLE_WEIGHT, f"The conflict adds up to {weight}, which is not negative.")


# The certificate of a consistent race


def _proven_rejections(race: Race, table: _Table, certificate: ProvenCertificate) -> Iterator[Rejection]:
    first, second = _time(race.query.first), _time(race.query.second)
    lower, upper = certificate.gap.lo, certificate.gap.hi
    lower_chain = _Path("lower chain", certificate.chains.lower)
    upper_chain = _Path("upper chain", certificate.chains.upper)
    yield from _unknown_steps(table, (lower_chain, upper_chain))
    yield from _broken_chain(table, lower_chain, second, first)
    yield from _broken_chain(table, upper_chain, first, second)
    yield from _chain_weight(table, lower_chain, -lower, f"the claimed lower bound {lower}")
    yield from _chain_weight(table, upper_chain, upper, f"the claimed upper bound {upper}")
    scenarios = _scenarios(certificate)
    for name, scenario in scenarios:
        yield from _scenario_shape(race, name, scenario)
    for name, scenario in scenarios:
        yield from _scenario_violation(race, name, scenario)
    for (name, scenario), gap in zip(scenarios, (lower, upper, 0)):
        yield from _scenario_gap(race, name, scenario, gap)
    yield from _tie(certificate)
    yield from _verdict(certificate)


def _broken_chain(table: _Table, chain: _Path, start: _Node, end: _Node) -> Iterator[Rejection]:
    inequalities = _known(table, chain)
    if not inequalities:
        yield Rejection(Reason.R_BROKEN_CHAIN, f"The {chain.name} is empty.")
        return
    if inequalities[0].start != start:
        yield Rejection(
            Reason.R_BROKEN_CHAIN,
            f"The {chain.name} starts at {_node(inequalities[0].start)} instead of {_node(start)}.",
        )
    jump = _jump(chain, inequalities)
    if jump is not None:
        yield Rejection(Reason.R_BROKEN_CHAIN, jump)
    if inequalities[-1].end != end:
        yield Rejection(
            Reason.R_BROKEN_CHAIN,
            f"The {chain.name} ends at {_node(inequalities[-1].end)} instead of {_node(end)}.",
        )


def _chain_weight(table: _Table, chain: _Path, needed: int, claim: str) -> Iterator[Rejection]:
    weight = _weight(_known(table, chain))
    if weight != needed:
        yield Rejection(
            Reason.R_CHAIN_WEIGHT,
            f"The {chain.name} adds up to {weight}, but {claim} needs a weight of {needed}.",
        )


# Scenarios, checked against the measurements as section 2 writes them, not against the inequalities above


def _scenarios(certificate: ProvenCertificate) -> list[tuple[str, Scenario]]:
    """The scenarios in the order of section 5.2, the tie scenario only where there is one."""
    named = [("lower scenario", certificate.scenarios.lower), ("upper scenario", certificate.scenarios.upper)]
    if certificate.scenarios.tie is not None:
        named.append(("tie scenario", certificate.scenarios.tie))
    return named


def _scenario_shape(race: Race, name: str, scenario: Scenario) -> Iterator[Rejection]:
    clocks = [clock.id for clock in race.clocks]
    yield from _named_values(name, "correction", "clock", clocks, scenario.corrections)
    yield from _named_values(name, "time", "event", race.events, scenario.times)


def _named_values(
    name: str, value: str, owner: str, expected: Sequence[str], found: Mapping[str, int]
) -> Iterator[Rejection]:
    for missing in expected:
        if missing not in found:
            yield Rejection(
                Reason.R_SCENARIO_SHAPE, f"The {name} has no {value} for the {owner} {_shown(missing)}."
            )
    known = set(expected)
    for extra in found:
        if extra not in known:
            yield Rejection(
                Reason.R_SCENARIO_SHAPE,
                f"The {name} gives a {value} to {_shown(extra)}, which is not a {owner} of the race.",
            )


def _scenario_violation(race: Race, name: str, scenario: Scenario) -> Iterator[Rejection]:
    corrections, times = scenario.corrections, scenario.times
    for clock in race.clocks:
        value, held = corrections[clock.id], clock.correction
        if not held.lo <= value <= held.hi:
            difference = _node(_correction(clock.id))
            yield _violation(name, f"clock {_shown(clock.id)}", difference, value, held.lo, held.hi)
    for seen in race.observations:
        value = times[seen.event] - corrections[seen.clock]
        lo, hi = seen.reading - seen.error, seen.reading + seen.error
        if not lo <= value <= hi:
            difference = f"{_node(_time(seen.event))} - {_node(_correction(seen.clock))}"
            yield _violation(name, f"observation {_shown(seen.id)}", difference, value, lo, hi)
    for sync in race.syncs:
        value, held = corrections[sync.target] - corrections[sync.source], sync.range
        if not held.lo <= value <= held.hi:
            difference = f"{_node(_correction(sync.target))} - {_node(_correction(sync.source))}"
            yield _violation(name, f"sync {_shown(sync.id)}", difference, value, held.lo, held.hi)


def _violation(name: str, measurement: str, difference: str, value: int, lo: int, hi: int) -> Rejection:
    return Rejection(
        Reason.R_SCENARIO_VIOLATION,
        f"The {name} breaks {measurement}: {difference} = {value} is outside [{lo}, {hi}].",
    )


def _scenario_gap(race: Race, name: str, scenario: Scenario, needed: int) -> Iterator[Rejection]:
    gap = scenario.times[race.query.second] - scenario.times[race.query.first]
    if gap != needed:
        yield Rejection(Reason.R_SCENARIO_GAP, f"The {name} has gap {gap} instead of {needed}.")


def _tie(certificate: ProvenCertificate) -> Iterator[Rejection]:
    lower, upper = certificate.gap.lo, certificate.gap.hi
    possible = lower <= 0 <= upper
    present = certificate.scenarios.tie is not None
    if possible and not present:
        yield Rejection(
            Reason.R_TIE, f"The tie scenario is missing, although the gap [{lower}, {upper}] allows a tie."
        )
    if present and not possible:
        yield Rejection(
            Reason.R_TIE, f"The tie scenario is present, although the gap [{lower}, {upper}] allows no tie."
        )


# The verdict, from the table of section 4. verdict.py holds the same table for the audit; it is written
# again here for the same reason as the inequalities.


def _verdict(certificate: ProvenCertificate) -> Iterator[Rejection]:
    lower, upper = certificate.gap.lo, certificate.gap.hi
    follows = _verdict_of(lower, upper)
    if certificate.verdict is not follows:
        expected = "no verdict" if follows is None else follows.value
        yield Rejection(
            Reason.R_VERDICT,
            f"The gap [{lower}, {upper}] gives {expected}, "
            f"but the certificate claims {certificate.verdict.value}.",
        )


def _verdict_of(lower: int, upper: int) -> Verdict | None:
    # Accepted scenarios at both bounds come first, so lower <= upper here; None only keeps this total.
    if lower > upper:
        return None
    if lower > 0:
        return Verdict.A_PROVEN
    if upper < 0:
        return Verdict.B_PROVEN
    if lower == upper == 0:
        return Verdict.TIE_PROVEN
    if lower == 0:
        return Verdict.A_OR_TIE
    if upper == 0:
        return Verdict.B_OR_TIE
    return Verdict.UNDECIDED


# Text


_SHOWN_LENGTH = 40


def _shown(name: str) -> str:
    """A name taken from the input, quoted, in printable ASCII and at most 40 characters long, so that a
    certificate cannot put control characters or pages of text into a detail."""
    escaped = ascii(name)[1:-1]
    if len(escaped) > _SHOWN_LENGTH:
        escaped = escaped[: _SHOWN_LENGTH - 3] + "..."
    return f"'{escaped}'"


def _node(node: _Node) -> str:
    quantity, name = node
    if quantity is _Quantity.ZERO:
        return "ZERO"
    return f"{quantity.value}({_shown(name)})"
