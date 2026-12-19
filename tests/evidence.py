"""Checks of chains, conflicts, scenarios and certificates, written out from SPEC.md so that none of them
relies on the solver.

Steps are followed with the tables of section 5.1 and scenarios are checked with the inequalities of
section 2. A node is ("ZERO", ""), ("C", clock) or ("T", event).
"""

from __future__ import annotations

from collections.abc import Sequence

from finishproof.domain.certificate import Certificate, ConflictCertificate
from finishproof.domain.model import MeasurementKind, Race, Scenario, Side, Step

Node = tuple[str, str]
ZERO: Node = ("ZERO", "")


def C(clock_id: str) -> Node:
    return ("C", clock_id)


def T(event: str) -> Node:
    return ("T", event)


# Steps and chains, from the tables of SPEC.md section 5.1.


def measurement(race_: Race, kind: MeasurementKind, id_: str) -> tuple[Node, Node, int, int]:
    """x, y, lo and hi of the measurement lo <= y - x <= hi."""
    if kind is MeasurementKind.CLOCK:
        (measured,) = [one for one in race_.clocks if one.id == id_]
        return ZERO, C(measured.id), measured.correction.lo, measured.correction.hi
    if kind is MeasurementKind.OBSERVATION:
        (seen,) = [one for one in race_.observations if one.id == id_]
        return C(seen.clock), T(seen.event), seen.reading - seen.error, seen.reading + seen.error
    (synced,) = [one for one in race_.syncs if one.id == id_]
    return C(synced.source), C(synced.target), synced.range.lo, synced.range.hi


def inequality(race_: Race, step: Step) -> tuple[Node, Node, int]:
    """Where a step goes from, where it goes to, and its weight."""
    x, y, lo, hi = measurement(race_, step.kind, step.id)
    return (x, y, hi) if step.side is Side.UPPER else (y, x, -lo)


def weights(race_: Race, chain: Sequence[Step]) -> list[int]:
    return [inequality(race_, step)[2] for step in chain]


def walk(race_: Race, chain: Sequence[Step]) -> tuple[list[Node], int]:
    """The nodes that a chain visits and its total weight. Each step starts where the previous one ended."""
    assert len(chain) > 0, "a chain is never empty"
    nodes = [inequality(race_, chain[0])[0]]
    total = 0
    for step in chain:
        start, end, weight = inequality(race_, step)
        assert start == nodes[-1], f"{step} does not start where the previous step ended"
        nodes.append(end)
        total += weight
    return nodes, total


def ends_and_weight(race_: Race, chain: Sequence[Step]) -> tuple[Node, Node, int]:
    """Where a chain starts, where it ends, and its total weight."""
    nodes, total = walk(race_, chain)
    return nodes[0], nodes[-1], total


def assert_proves(
    race_: Race, chain: Sequence[Step], start: Node, end: Node, weight: int, *, simple: bool = True
) -> None:
    """The chain is a path from start to end proving end - start <= weight."""
    nodes, total = walk(race_, chain)
    assert (nodes[0], nodes[-1]) == (start, end)
    if simple:
        assert len(set(nodes)) == len(nodes), "a solver chain visits no node twice"
    assert total == weight


def closed_weight(race_: Race, chain: Sequence[Step], *, simple: bool = True) -> int:
    """Check that the chain is a closed path of negative weight and return its weight."""
    nodes, total = walk(race_, chain)
    assert nodes[0] == nodes[-1], "a conflict ends where it starts"
    if simple:
        assert len(set(nodes[1:])) == len(nodes) - 1, "a solver conflict visits no other node twice"
    assert total < 0
    return total


# Scenarios, from the inequalities of SPEC.md section 2.


def broken_measurements(race_: Race, scenario: Scenario) -> list[str]:
    corrections, times = scenario.corrections, scenario.times
    broken = [
        measured.id
        for measured in race_.clocks
        if not measured.correction.lo <= corrections[measured.id] <= measured.correction.hi
    ]
    broken += [
        seen.id
        for seen in race_.observations
        if not seen.reading - seen.error
        <= times[seen.event] - corrections[seen.clock]
        <= seen.reading + seen.error
    ]
    broken += [
        synced.id
        for synced in race_.syncs
        if not synced.range.lo <= corrections[synced.target] - corrections[synced.source] <= synced.range.hi
    ]
    return broken


def gap_of(race_: Race, scenario: Scenario) -> int:
    return scenario.times[race_.query.second] - scenario.times[race_.query.first]


def assert_reaches(race_: Race, scenario: Scenario, gap: int) -> None:
    """The scenario names every clock and every event and nothing else, holds, and has this gap."""
    assert set(scenario.corrections) == {measured.id for measured in race_.clocks}
    assert set(scenario.times) == {seen.event for seen in race_.observations}
    values = [*scenario.corrections.values(), *scenario.times.values()]
    assert all(type(value) is int for value in values)
    assert broken_measurements(race_, scenario) == []
    assert gap_of(race_, scenario) == gap


# Certificates, from SPEC.md sections 5.2 and 5.3.


def assert_evidence(race_: Race, certificate: Certificate, *, simple: bool = True) -> None:
    """The certificate answers the query of the race, and its evidence proves the bounds that it claims:
    chains of the claimed weights, scenarios that reach them, a tie scenario exactly when a tie is possible;
    or a closed chain of negative weight. The solver produces simple paths, but section 5 allows repeated
    nodes in certificates from elsewhere. Whether the verdict and the bounds are right is left to the caller.
    """
    assert certificate.query == race_.query
    if isinstance(certificate, ConflictCertificate):
        closed_weight(race_, certificate.conflict, simple=simple)
        return
    lower, upper = certificate.gap.lo, certificate.gap.hi
    assert type(lower) is int and type(upper) is int
    assert lower <= upper
    first, second = T(race_.query.first), T(race_.query.second)
    assert_proves(race_, certificate.chains.upper, first, second, upper, simple=simple)
    assert_proves(race_, certificate.chains.lower, second, first, -lower, simple=simple)
    assert_reaches(race_, certificate.scenarios.upper, upper)
    assert_reaches(race_, certificate.scenarios.lower, lower)
    tie = certificate.scenarios.tie
    if lower <= 0 <= upper:
        assert tie is not None
        assert_reaches(race_, tie, 0)
    else:
        assert tie is None
