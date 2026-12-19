"""Small builders for races in the shape of the race file of SPEC.md section 3."""

from __future__ import annotations

from collections.abc import Iterable

from finishproof.domain.model import Clock, Interval, Observation, Query, Race, Sync


def clock(clock_id: str, lo: int, hi: int) -> Clock:
    return Clock(clock_id, Interval(lo, hi))


def observation(observation_id: str, event: str, clock_id: str, reading: int, error: int) -> Observation:
    return Observation(observation_id, event, clock_id, reading, error)


def sync(sync_id: str, source: str, target: str, lo: int, hi: int) -> Sync:
    return Sync(sync_id, source, target, Interval(lo, hi))


def race(
    clocks: Iterable[Clock],
    observations: Iterable[Observation],
    syncs: Iterable[Sync] = (),
    query: tuple[str, str] = ("A", "B"),
) -> Race:
    return Race(tuple(clocks), tuple(observations), tuple(syncs), Query(*query))


def photo_finish(sync_lo: int = -4, sync_hi: int = 4) -> Race:
    """The race of SPEC.md section 3, with another sync range if one is given."""
    return race(
        [clock("left", -2, 2), clock("right", -2, 2)],
        [observation("o1", "A", "left", 10000, 1), observation("o2", "B", "right", 10005, 1)],
        [sync("s1", "left", "right", sync_lo, sync_hi)],
    )
