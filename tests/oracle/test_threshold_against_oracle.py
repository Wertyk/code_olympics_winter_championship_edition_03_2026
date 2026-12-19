"""The threshold and the oracle give the same answers for a thousand small races with a sync.

For each race the oracle visits every integer scenario with the range of the sync replaced by [-k, k], for
every k from 0 up to the first k at which the sync no longer restricts anything. The corrections stay within
their clock intervals, so C(to) - C(from) never leaves [lo(to) - hi(from), hi(to) - lo(from)], and from the
larger of the two ends in absolute value on [-k, k] contains it: the race there is the race without the sync,
as the race at K = 2 000 000 000 000 is. The answer is read off these runs as SPEC.md section 7 defines it.

The variety of the races is counted in the same run that compares them, by the result that the oracle gives.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from random import Random

from finishproof.application.threshold import ThresholdReport, threshold
from finishproof.domain.certificate import ConflictCertificate, ProvenCertificate
from finishproof.domain.model import Race
from finishproof.domain.threshold import ThresholdResult

from ..evidence import assert_evidence, assert_reaches, gap_of
from ..strategies import RaceFile, draw_race, race_from_file
from .brute_force import OracleAnswer, enumerate_race
from .test_audit_against_oracle import VERDICT_OF_OUTCOMES
from .test_brute_force import clock, observation, photo_finish, race, sync

# Some draws repeat an earlier race and sync, so more are drawn than the number of distinct ones required.
DRAWN = 1200
DISTINCT = 1000

ALWAYS = ThresholdResult.ALWAYS
AT_MOST = ThresholdResult.AT_MOST
NEVER = ThresholdResult.NEVER
INCONSISTENT = ThresholdResult.INCONSISTENT


@dataclass(frozen=True)
class Answer:
    result: ThresholdResult
    winner: str | None
    k: int | None
    smallest_consistent_k: int | None

    @property
    def certificate_k(self) -> int:
        if self.result is AT_MOST:
            assert self.k is not None
            return self.k
        if self.result is NEVER:
            assert self.smallest_consistent_k is not None
            return self.smallest_consistent_k
        return 2_000_000_000_000


def with_range(race_file: RaceFile, sync_id: str, k: int) -> RaceFile:
    syncs = [{**one, "range": [-k, k]} if one["id"] == sync_id else one for one in race_file["sync"]]
    return {**race_file, "sync": syncs}


def unrestricted_from(race_file: RaceFile, sync_id: str) -> int:
    corrections = {one["id"]: one["correction"] for one in race_file["clocks"]}
    (synced,) = [one for one in race_file["sync"] if one["id"] == sync_id]
    (lo_from, hi_from), (lo_to, hi_to) = corrections[synced["from"]], corrections[synced["to"]]
    return max(0, hi_to - lo_from, hi_from - lo_to)


def winner_seen(race_file: RaceFile, answer: OracleAnswer) -> str | None:
    first, second = race_file["query"]
    if answer.outcomes == {"A"}:
        return str(first)
    if answer.outcomes == {"B"}:
        return str(second)
    return None


def oracle_threshold(race_file: RaceFile, sync_id: str) -> tuple[Answer, list[OracleAnswer]]:
    """The answer of section 7 read off the oracle, and the oracle's answer for each k from 0 on."""
    last = unrestricted_from(race_file, sync_id)
    seen = [enumerate_race(with_range(race_file, sync_id, k)) for k in range(last + 1)]
    consistent = [k for k, answer in enumerate(seen) if answer.consistent]
    if not consistent:
        return Answer(INCONSISTENT, None, None, None), seen
    smallest = consistent[0]
    # Section 7 says that a larger k only adds scenarios; the table could not be read off otherwise.
    assert consistent == list(range(smallest, last + 1))
    winners = [winner_seen(race_file, answer) for answer in seen]
    proven = [k for k, winner in enumerate(winners) if winner is not None]
    if not proven:
        return Answer(NEVER, None, None, smallest), seen
    assert proven == list(range(smallest, proven[-1] + 1))
    assert len({winners[k] for k in proven}) == 1
    if proven[-1] == last:
        return Answer(ALWAYS, winners[last], None, smallest), seen
    return Answer(AT_MOST, winners[smallest], proven[-1], smallest), seen


def assert_evidence_of(
    race_: Race, sync_id: str, report: ThresholdReport, expected: Answer, seen: list[OracleAnswer]
) -> None:
    """Section 7 determines which evidence is required and which race each part must answer."""
    k = expected.certificate_k
    assert type(report.certificate_k) is int and report.certificate_k == k
    at_certificate = race_.with_sync_limit(sync_id, k)
    oracle_there = seen[min(k, len(seen) - 1)]
    if oracle_there.consistent:
        assert type(report.certificate) is ProvenCertificate
        bounds = report.certificate.gap
        assert (bounds.lo, bounds.hi) == (oracle_there.lower, oracle_there.upper)
    else:
        assert type(report.certificate) is ConflictCertificate
    assert report.certificate.verdict is VERDICT_OF_OUTCOMES[oracle_there.outcomes]
    assert_evidence(at_certificate, report.certificate)

    smallest = expected.smallest_consistent_k
    scenario = report.smallest_consistent_scenario
    if smallest is None:
        assert scenario is None
    else:
        assert scenario is not None
        first = seen[smallest]
        assert first.lower is not None and first.upper is not None
        gap = gap_of(race_, scenario)
        assert first.lower <= gap <= first.upper
        assert_reaches(race_.with_sync_limit(sync_id, smallest), scenario, gap)
    if smallest is not None and smallest > 0:
        assert type(report.conflict_below) is ConflictCertificate
        assert not seen[smallest - 1].consistent
        assert_evidence(race_.with_sync_limit(sync_id, smallest - 1), report.conflict_below)
    else:
        assert report.conflict_below is None

    counterexample = report.counterexample
    if expected.result is AT_MOST:
        assert expected.k is not None and counterexample is not None
        after = expected.k + 1
        assert type(counterexample.k) is int and counterexample.k == after
        gap = counterexample.gap
        assert type(gap) is int
        assert_reaches(race_.with_sync_limit(sync_id, after), counterexample.scenario, gap)
        assert (gap <= 0) if expected.winner == race_.query.first else (gap >= 0)
    else:
        assert counterexample is None


def compared(race_file: RaceFile, sync_id: str) -> Answer:
    """Check the threshold of the sync against the oracle and its evidence against the race; return the
    answer of the oracle."""
    expected, seen = oracle_threshold(race_file, sync_id)
    race_ = race_from_file(race_file)
    report = threshold(race_, sync_id)
    assert report.sync == sync_id
    assert type(report.k) is type(expected.k)
    assert type(report.smallest_consistent_k) is type(expected.smallest_consistent_k)
    found = Answer(report.result, report.winner, report.k, report.smallest_consistent_k)
    assert found == expected
    assert_evidence_of(race_, sync_id, report, expected, seen)
    return expected


def two_clocks(lo: int, hi: int, reading: int) -> RaceFile:
    """With p fixed at zero the gap is the reading of B plus the correction of q."""
    return race(
        [clock("p", 0, 0), clock("q", lo, hi)],
        [observation("a", "A", "p", 0, 0), observation("b", "B", "q", reading, 0)],
        [sync("s1", "p", "q", -1, 1)],
    )


def test_a_win_only_at_zero_has_a_counterexample_at_one_with_gap_zero() -> None:
    race_file = two_clocks(-1, 1, 1)
    assert compared(race_file, "s1") == Answer(AT_MOST, "A", 0, 0)
    report = threshold(race_from_file(race_file), "s1")
    assert report.certificate_k == 0
    assert report.counterexample is not None
    assert (report.counterexample.k, report.counterexample.gap) == (1, 0)


def test_photo_finish_last_winning_limit_matches_enumeration() -> None:
    assert compared(photo_finish(-4, 4), "s1") == Answer(AT_MOST, "A", 2, 0)


def test_evidence_matches_the_oracle_for_every_threshold_result() -> None:
    inconsistent = two_clocks(-1, 1, 1)
    inconsistent["sync"].append(sync("s2", "p", "q", 2, 2))
    cases = [
        (two_clocks(-1, 1, 2), Answer(ALWAYS, "A", None, 0)),
        (two_clocks(-6, -3, 5), Answer(AT_MOST, "A", 4, 3)),
        (two_clocks(-3, -1, 1), Answer(NEVER, None, None, 1)),
        (inconsistent, Answer(INCONSISTENT, None, None, None)),
    ]
    assert {expected.result for _, expected in cases} == set(ThresholdResult)
    for race_file, expected in cases:
        assert compared(race_file, "s1") == expected


def test_threshold_and_oracle_agree_on_1000_distinct_races_with_a_sync_and_every_result_is_common() -> None:
    answer_of_case: dict[str, Answer] = {}

    random = Random(710)
    for _ in range(DRAWN):
        race_file = draw_race(random.randint, with_sync=True)
        sync_id = random.choice(race_file["sync"])["id"]
        answer_of_case[repr((race_file, sync_id))] = compared(race_file, sync_id)

    distinct = len(answer_of_case)
    assert distinct >= DISTINCT
    results = Counter(answer.result for answer in answer_of_case.values())
    # Every result in at least 5 percent of the distinct races.
    rare = {result.value: results[result] for result in ThresholdResult if results[result] * 20 < distinct}
    assert rare == {}
