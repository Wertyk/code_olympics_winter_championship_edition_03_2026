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

from hypothesis import given, settings
from hypothesis import strategies as st

from finishproof.application.threshold import ThresholdReport, threshold
from finishproof.domain.certificate import ProvenCertificate
from finishproof.domain.model import Race
from finishproof.domain.threshold import ThresholdResult

from ..evidence import assert_evidence, broken_measurements, closed_weight, gap_of
from ..strategies import RaceFile, race_files, race_from_file
from .brute_force import OracleAnswer, enumerate_race

# Some draws repeat an earlier race and sync, so more are drawn than the number of distinct ones required.
DRAWN = 1200
DISTINCT = 1000
COMPARISON = settings(derandomize=True, database=None, deadline=None, max_examples=DRAWN)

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


@st.composite
def synced_races(draw: st.DrawFn) -> tuple[RaceFile, str]:
    race_file = draw(race_files(with_sync=True))
    sync_id = draw(st.sampled_from([one["id"] for one in race_file["sync"]]))
    return race_file, sync_id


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


def assert_evidence_of(race_: Race, sync_id: str, report: ThresholdReport, seen: list[OracleAnswer]) -> None:
    """Every part of the evidence holds by tests/evidence.py, and the certificate has the bounds that the
    oracle sees at its k."""
    at_certificate = race_.with_sync_limit(sync_id, report.certificate_k)
    assert_evidence(at_certificate, report.certificate)
    oracle_there = seen[min(report.certificate_k, len(seen) - 1)]
    if isinstance(report.certificate, ProvenCertificate):
        bounds = report.certificate.gap
        assert (bounds.lo, bounds.hi) == (oracle_there.lower, oracle_there.upper)
    else:
        assert not oracle_there.consistent
    if report.conflict_below is not None:
        assert report.smallest_consistent_k is not None
        below = race_.with_sync_limit(sync_id, report.smallest_consistent_k - 1)
        closed_weight(below, report.conflict_below.conflict)
    if report.counterexample is not None:
        after = race_.with_sync_limit(sync_id, report.counterexample.k)
        assert broken_measurements(after, report.counterexample.scenario) == []
        gap = gap_of(after, report.counterexample.scenario)
        assert report.counterexample.gap == gap
        assert (gap <= 0) if report.winner == race_.query.first else (gap >= 0)


def compared(race_file: RaceFile, sync_id: str) -> Answer:
    """Check the threshold of the sync against the oracle and its evidence against the race; return the
    answer of the oracle."""
    expected, seen = oracle_threshold(race_file, sync_id)
    race_ = race_from_file(race_file)
    report = threshold(race_, sync_id)
    found = Answer(report.result, report.winner, report.k, report.smallest_consistent_k)
    assert found == expected
    assert_evidence_of(race_, sync_id, report, seen)
    return expected


def test_threshold_and_oracle_agree_on_1000_distinct_races_with_a_sync_and_every_result_is_common() -> None:
    answer_of_case: dict[str, Answer] = {}

    @COMPARISON
    @given(synced_races())
    def compare(case: tuple[RaceFile, str]) -> None:
        race_file, sync_id = case
        answer_of_case[repr(case)] = compared(race_file, sync_id)

    compare()
    distinct = len(answer_of_case)
    assert distinct >= DISTINCT
    results = Counter(answer.result for answer in answer_of_case.values())
    # Every result in at least 5 percent of the distinct races.
    rare = {result.value: results[result] for result in ThresholdResult if results[result] * 20 < distinct}
    assert rare == {}
