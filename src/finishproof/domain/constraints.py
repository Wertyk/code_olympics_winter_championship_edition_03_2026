"""The race as a graph of difference constraints, as in the tables of SPEC.md section 5.1.

An edge from `start` to `end` with `weight` w states value(end) - value(start) <= w. Each measurement
lo <= y - x <= hi gives two edges: its upper side from x to y with weight hi, and its lower side from y to x
with weight -lo. Measurements are never merged, even when they join the same two nodes, so that every one of
them stays available as evidence.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum

from finishproof.domain.model import MeasurementKind, Race, Side, Step


class NodeKind(Enum):
    ZERO = "zero"
    CORRECTION = "correction"
    TIME = "time"


@dataclass(frozen=True, slots=True)
class Node:
    """ZERO, the correction C(name) of a clock, or the time T(name) of an event.

    The kind keeps a clock and an event of the same name apart.
    """

    kind: NodeKind
    name: str


ZERO = Node(NodeKind.ZERO, "")


def correction_of(clock: str) -> Node:
    return Node(NodeKind.CORRECTION, clock)


def time_of(event: str) -> Node:
    return Node(NodeKind.TIME, event)


@dataclass(frozen=True, slots=True)
class Edge:
    start: Node
    end: Node
    weight: int
    step: Step


@dataclass(frozen=True, slots=True)
class _Measurement:
    """lo <= y - x <= hi, named by its kind and identifier."""

    kind: MeasurementKind
    id: str
    x: Node
    y: Node
    lo: int
    hi: int


def edges_of(race: Race) -> tuple[Edge, ...]:
    """Two edges for each measurement, upper then lower, in the order of the race file:
    clocks, then observations, then syncs."""
    return tuple(edge for measurement in _measurements(race) for edge in _edge_pair(measurement))


def _measurements(race: Race) -> Iterator[_Measurement]:
    for clock in race.clocks:
        correction = clock.correction
        yield _Measurement(
            MeasurementKind.CLOCK, clock.id, ZERO, correction_of(clock.id), correction.lo, correction.hi
        )
    for observation in race.observations:
        yield _Measurement(
            MeasurementKind.OBSERVATION,
            observation.id,
            correction_of(observation.clock),
            time_of(observation.event),
            observation.reading - observation.error,
            observation.reading + observation.error,
        )
    for sync in race.syncs:
        yield _Measurement(
            MeasurementKind.SYNC,
            sync.id,
            correction_of(sync.source),
            correction_of(sync.target),
            sync.range.lo,
            sync.range.hi,
        )


def _edge_pair(measurement: _Measurement) -> tuple[Edge, Edge]:
    kind, id_ = measurement.kind, measurement.id
    upper = Edge(measurement.x, measurement.y, measurement.hi, Step(kind, id_, Side.UPPER))
    lower = Edge(measurement.y, measurement.x, -measurement.lo, Step(kind, id_, Side.LOWER))
    return upper, lower
