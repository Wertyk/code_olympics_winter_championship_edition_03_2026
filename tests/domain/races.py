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


LIMIT = 10**12
LIMIT_CLOCKS = tuple(f"c{index:02d}" for index in range(32))
# The scenario that every measurement of limit_race is built around.
LIMIT_CORRECTIONS = tuple(LIMIT - 7_777_777 * (index + 1) for index in range(32))
LIMIT_FLASHES = 30


def limit_race(contradiction: bool) -> Race:
    """A race at the limits of SPEC.md section 3.1 whose bounds, or whose conflict, run along one long chain.

    32 clocks and 32 events: A, B and the flashes F01 to F30. Flash Fj was seen by clocks j - 1 and j with
    error 1, and a tight sync t30 joins clock 30 to clock 31. A is read by clock 0 and B by clock 31. The
    clocks and every other sync are so loose that no path through them is short. With `contradiction`, sync z
    claims that C(c31) - C(c00) is one more than the chain allows; otherwise z is loose as well.

    Every measurement holds for C(ci) = LIMIT_CORRECTIONS[i], T(A) = 0, T(B) = 3 and T(Fj) = 1000 j, except z
    when it contradicts. 32 clocks, 62 observations and 162 syncs make 256 measurements.
    """
    clocks = [clock(name, -LIMIT, LIMIT) for name in LIMIT_CLOCKS]
    observations = [
        _limit_observation("a", "A", 0, 0, 5),
        *_limit_flashes(),
        _limit_observation("b", "B", 31, 3, 7),
    ]
    syncs = [_loose_sync(f"s{number:03d}", number % 32, _partner(number)) for number in range(160)]
    tight = LIMIT_CORRECTIONS[31] - LIMIT_CORRECTIONS[30]
    syncs.append(sync("t30", LIMIT_CLOCKS[30], LIMIT_CLOCKS[31], tight - 1, tight + 1))
    if contradiction:
        # The chain allows C(c31) - C(c00) up to the true difference plus 2 for each flash and 1 for t30.
        claimed = LIMIT_CORRECTIONS[31] - LIMIT_CORRECTIONS[0] + 2 * LIMIT_FLASHES + 1 + 1
        syncs.append(sync("z", LIMIT_CLOCKS[0], LIMIT_CLOCKS[31], claimed, claimed))
    else:
        syncs.append(_loose_sync("z", 0, 31))
    return race(clocks, observations, syncs)


def _limit_observation(observation_id: str, event: str, index: int, time: int, error: int) -> Observation:
    return observation(observation_id, event, LIMIT_CLOCKS[index], time - LIMIT_CORRECTIONS[index], error)


def _limit_flashes() -> list[Observation]:
    # From the last flash to the first, so that one pass over the measurements in file order carries the
    # distances from A along the chain by a single flash.
    flashes = []
    for number in range(LIMIT_FLASHES, 0, -1):
        event = f"F{number:02d}"
        for index in (number - 1, number):
            flash_id = f"f{number:02d}{LIMIT_CLOCKS[index]}"
            flashes.append(_limit_observation(flash_id, event, index, 1000 * number, 1))
    return flashes


def _partner(number: int) -> int:
    """Another clock than number % 32: 1, 8, 15, 22 or 29 further on."""
    return (number % 32 + 1 + 7 * (number // 32)) % 32


def _loose_sync(sync_id: str, source: int, target: int) -> Sync:
    difference = LIMIT_CORRECTIONS[target] - LIMIT_CORRECTIONS[source]
    slack = LIMIT - 3 * 10**8
    return sync(sync_id, LIMIT_CLOCKS[source], LIMIT_CLOCKS[target], difference - slack, difference + slack)
