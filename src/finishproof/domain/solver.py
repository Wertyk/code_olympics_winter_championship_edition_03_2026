"""Exact bounds of the gap, the scenarios that reach them, and a conflict when no scenario exists.

In the graph of `constraints.edges_of` a path from x to y of weight w proves value(y) - value(x) <= w, so the
shortest distances are the tightest bounds and the shortest paths are their proofs. Weights may be negative,
hence Bellman-Ford.

Nodes and arcs are visited in the order of the race file and a distance changes only when it strictly falls,
so one race always gives the same chains and scenarios, whatever the hash seed.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from finishproof.domain.constraints import ZERO, Node, correction_of, edges_of, time_of
from finishproof.domain.model import Race, Scenario, Step


@dataclass(frozen=True, slots=True)
class Solution:
    """The gap lies in [lower, upper] and both ends are reached.

    `upper_chain` leads from T(A) to T(B) with weight `upper`, `lower_chain` from T(B) to T(A) with weight
    -`lower`. The tie scenario has gap 0, and there is one exactly when lower <= 0 <= upper.
    """

    lower: int
    upper: int
    lower_chain: tuple[Step, ...]
    upper_chain: tuple[Step, ...]
    lower_scenario: Scenario
    upper_scenario: Scenario
    tie_scenario: Scenario | None


@dataclass(frozen=True, slots=True)
class Conflict:
    """A closed chain of negative weight: the measurements on it cannot all hold."""

    chain: tuple[Step, ...]


# (start, end, weight) between positions in the list of nodes: value(end) - value(start) <= weight.
_Arc = tuple[int, int, int]


@dataclass(frozen=True, slots=True)
class _Paths:
    """Shortest distances from one source, and for every other node the arc of its shortest path that ends
    there."""

    distance: Mapping[int, int]
    via: Mapping[int, int]


@dataclass(frozen=True, slots=True)
class _Cycle:
    """Arcs, in order, of a closed path of negative weight."""

    arcs: tuple[int, ...]


def solve(race: Race) -> Solution | Conflict:
    nodes = _nodes(race)
    position = {node: index for index, node in enumerate(nodes)}
    edges = edges_of(race)
    arcs = tuple((position[edge.start], position[edge.end], edge.weight) for edge in edges)
    steps = tuple(edge.step for edge in edges)
    first, second = position[time_of(race.query.first)], position[time_of(race.query.second)]

    from_first = _shortest_paths(len(nodes), arcs, first)
    if isinstance(from_first, _Cycle):
        return _conflict(arcs, steps, from_first)
    # Every node is connected with ZERO in both directions, so a negative cycle would be reachable from T(A)
    # too, and the run from there would have found it. Without one, the passes alone settle every distance.
    from_second = _settle(len(nodes), arcs, second)
    # T(A) = T(B) as two arcs of weight 0. They are not measurements, so no chain is ever taken from this run.
    tied = _shortest_paths(len(nodes), arcs + ((first, second, 0), (second, first, 0)), first)
    return Solution(
        lower=-from_second.distance[first],
        upper=from_first.distance[second],
        lower_chain=_chain(arcs, steps, from_second, first),
        upper_chain=_chain(arcs, steps, from_first, second),
        lower_scenario=_scenario(race, position, from_second),
        upper_scenario=_scenario(race, position, from_first),
        tie_scenario=None if isinstance(tied, _Cycle) else _scenario(race, position, tied),
    )


def _nodes(race: Race) -> tuple[Node, ...]:
    corrections = (correction_of(clock.id) for clock in race.clocks)
    return (ZERO, *corrections, *(time_of(event) for event in race.events))


def _shortest_paths(node_count: int, arcs: Sequence[_Arc], source: int) -> _Paths | _Cycle:
    """The shortest distances from the source, or a negative cycle that can be reached from it."""
    paths = _settle(node_count, arcs, source)
    for index, arc in enumerate(arcs):
        if _offer(paths.distance, arc) is not None:
            return _Cycle(_cycle_before(arcs, {**paths.via, arc[1]: index}, arc[1], node_count))
    return paths


def _settle(node_count: int, arcs: Sequence[_Arc], source: int) -> _Paths:
    """The distances after the passes of Bellman-Ford: the shortest ones unless a negative cycle can be
    reached from the source."""
    distance = {source: 0}
    via: dict[int, int] = {}
    # A path that visits no node twice has at most node_count - 1 arcs, and after pass n no distance exceeds
    # the weight of any path of n arcs or fewer.
    for _ in range(node_count - 1):
        if not _relax_all(arcs, distance, via):
            break
    return _Paths(distance, via)


def _relax_all(arcs: Sequence[_Arc], distance: dict[int, int], via: dict[int, int]) -> bool:
    lowered = False
    for index, arc in enumerate(arcs):
        offered = _offer(distance, arc)
        if offered is not None:
            distance[arc[1]], via[arc[1]] = offered, index
            lowered = True
    return lowered


def _offer(distance: Mapping[int, int], arc: _Arc) -> int | None:
    """The distance that the arc offers to its end, if it is shorter than the one known."""
    start, end, weight = arc
    if start not in distance:
        return None
    offered = distance[start] + weight
    if end in distance and distance[end] <= offered:
        return None
    return offered


def _cycle_before(
    arcs: Sequence[_Arc], via: Mapping[int, int], lowered: int, node_count: int
) -> tuple[int, ...]:
    """The negative cycle that the trail of `via` arcs leading to `lowered` runs into.

    The `via` of `lowered` is the arc that still offers it a shorter distance, and below that distance counts
    as the distance of `lowered`. While an arc is the `via` of its end, distance[end] >= distance[start] +
    weight: it held with equality when the arc was chosen, and afterwards the start can only fall. Two
    consequences:

    - Followed back, the trail never stops at the source. If it did, it would be a path without repeated
      nodes whose weight is at most distance[lowered], yet `lowered` was just pushed below every such path,
      all of which the full passes had found. So after node_count steps back the trail is inside a cycle.
    - That cycle is negative. Adding the inequality above around it gives 0 >= its weight, and the arc that
      closed it last made its end fall strictly, which makes the inequality of the next arc strict.
    """
    node = lowered
    for _ in range(node_count):
        node = arcs[via[node]][0]
    # Walking back from a node on the cycle collects its arcs in reverse until the walk returns to that node.
    backwards = [via[node]]
    while arcs[backwards[-1]][0] != node:
        backwards.append(via[arcs[backwards[-1]][0]])
    return tuple(reversed(backwards))


def _conflict(arcs: Sequence[_Arc], steps: Sequence[Step], cycle: _Cycle) -> Conflict:
    # Start at the node that comes first in the race, so that a conflict through ZERO starts and ends there.
    starts = [arcs[index][0] for index in cycle.arcs]
    begin = starts.index(min(starts))
    ordered = cycle.arcs[begin:] + cycle.arcs[:begin]
    return Conflict(tuple(steps[index] for index in ordered))


def _chain(arcs: Sequence[_Arc], steps: Sequence[Step], paths: _Paths, target: int) -> tuple[Step, ...]:
    # Without a negative cycle the `via` arcs form a tree around the source, which alone has no `via`, so the
    # walk back from the target ends there and repeats no node. Once nothing can be lowered every `via` arc
    # holds with equality, so the weights add up to the distance of the target.
    backwards = []
    node = target
    while node in paths.via:
        index = paths.via[node]
        backwards.append(steps[index])
        node = arcs[index][0]
    return tuple(reversed(backwards))


def _scenario(race: Race, position: Mapping[Node, int], paths: _Paths) -> Scenario:
    # Once no arc can lower a distance, distance[end] <= distance[start] + weight for every arc, which is the
    # arc's own inequality with the distances as values. Subtracting one number from all of them keeps every
    # difference, so the distances shifted until ZERO is 0 satisfy every measurement: they are a scenario.
    distance = paths.distance
    zero = distance[position[ZERO]]
    return Scenario(
        {clock.id: distance[position[correction_of(clock.id)]] - zero for clock in race.clocks},
        {event: distance[position[time_of(event)]] - zero for event in race.events},
    )
