"""The use case threshold: how closely must the two clocks of one sync agree for a winner to be proven?

The search is a parameter, so that a test can pass a broken one. Whatever it answers, nothing leaves the use
case that its evidence does not prove (SPEC.md section 7). The certificates are checked by the independent
verifier against the race with the range of the sync replaced, as `verify --assume` checks them, and so are
the counterexample and the scenario at the smallest consistent k.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from finishproof.application.assumption import require_k
from finishproof.application.audit import InternalError
from finishproof.domain.certificate import Certificate, ConflictCertificate
from finishproof.domain.certify import certify
from finishproof.domain.model import LARGEST_K, Race, Scenario, Verdict, require_exact
from finishproof.domain.solver import Conflict
from finishproof.domain.threshold import Counterexample, Threshold, ThresholdResult, find_threshold
from finishproof.domain.verifier import Rejection, verify, verify_scenario

Finder = Callable[[Race, str], Threshold]


@dataclass(frozen=True, slots=True)
class ThresholdReport:
    """The answer of section 7 for the sync `sync`, with its evidence.

    `certificate` is the certificate of the race at `certificate_k`. `conflict_below` is the certificate of
    the race at smallest_consistent_k - 1, which is inconsistent, or None when that k is 0 or there is none.
    """

    sync: str
    result: ThresholdResult
    winner: str | None
    k: int | None
    smallest_consistent_k: int | None
    certificate_k: int
    certificate: Certificate
    counterexample: Counterexample | None
    smallest_consistent_scenario: Scenario | None
    conflict_below: ConflictCertificate | None


# The table of section 7: whether each result names a winner, a k, a smallest consistent k and a
# counterexample.
_CARRIES = {
    ThresholdResult.ALWAYS: (True, False, True, False),
    ThresholdResult.AT_MOST: (True, True, True, True),
    ThresholdResult.NEVER: (False, False, True, False),
    ThresholdResult.INCONSISTENT: (False, False, False, False),
}


def threshold(race: Race, sync_id: str, *, finder: Finder = find_threshold) -> ThresholdReport:
    """The threshold of the sync `sync_id` with verified evidence.

    InternalError if a check of the answer fails; UnknownSyncError if the race has no sync with this
    identifier.
    """
    require_exact(race, Race, "the race")
    require_exact(sync_id, str, "the id of a sync")
    found = finder(race, sync_id)
    try:
        return _checked_report(race, sync_id, found)
    except (TypeError, ValueError) as error:
        raise InternalError(f"the threshold search gave invalid evidence: {error}") from error


def _checked_report(race: Race, sync_id: str, found: Threshold) -> ThresholdReport:
    _check_values(found)
    _check_parts(found)
    certificate = certify(found.evidence_race, found.evidence)
    _check_verified(race, sync_id, found.evidence_k, certificate, "certificate")
    _check_winner(race, found, certificate)
    _check_counterexample(race, sync_id, found)
    conflict_below = _checked_conflict_below(race, sync_id, found)
    return ThresholdReport(
        sync=sync_id,
        result=found.result,
        winner=found.winner,
        k=found.k,
        smallest_consistent_k=found.smallest_consistent_k,
        certificate_k=found.evidence_k,
        certificate=certificate,
        counterexample=found.counterexample,
        smallest_consistent_scenario=found.smallest_consistent_scenario,
        conflict_below=conflict_below,
    )


def _check_values(found: Threshold) -> None:
    """Check types and limits before comparing a finder's values or doing arithmetic with them."""
    require_exact(found, Threshold, "the threshold")
    require_exact(found.result, ThresholdResult, "the threshold result")
    if found.winner is not None:
        require_exact(found.winner, str, "the winner")
    require_k(found.evidence_k)
    if found.k is not None:
        require_k(found.k)
    if found.smallest_consistent_k is not None:
        require_k(found.smallest_consistent_k)
    if found.counterexample is not None:
        require_exact(found.counterexample, Counterexample, "the counterexample")
        require_k(found.counterexample.k)
        require_exact(found.counterexample.gap, int, "the gap of the counterexample")


def _check_parts(found: Threshold) -> None:
    present = (
        found.winner is not None,
        found.k is not None,
        found.smallest_consistent_k is not None,
        found.counterexample is not None,
    )
    if present != _CARRIES[found.result]:
        raise InternalError(f"the threshold search answered {found.result.value} with the wrong parts")
    if found.k == LARGEST_K:
        raise InternalError("an AT_MOST threshold must allow a counterexample at the next k")
    about = {
        ThresholdResult.ALWAYS: LARGEST_K,
        ThresholdResult.AT_MOST: found.k,
        ThresholdResult.NEVER: found.smallest_consistent_k,
        ThresholdResult.INCONSISTENT: LARGEST_K,
    }[found.result]
    if found.evidence_k != about:
        raise InternalError(
            f"the evidence for {found.result.value} is about k = {found.evidence_k} instead of k = {about}"
        )


def _check_verified(race: Race, sync_id: str, k: int, certificate: Certificate, name: str) -> None:
    rejection = verify(race.with_sync_limit(sync_id, k), certificate)
    if rejection is not None:
        raise _rejected(f"the {name} for k = {k}", rejection)


def _rejected(what: str, rejection: Rejection) -> InternalError:
    reason, detail = rejection.reason.value, rejection.detail
    return InternalError(f"{what} was rejected: {reason}: {detail}", rejection)


def _check_winner(race: Race, found: Threshold, certificate: Certificate) -> None:
    if (type(certificate) is ConflictCertificate) is not (found.result is ThresholdResult.INCONSISTENT):
        raise InternalError(f"the certificate does not have the variant that {found.result.value} needs")
    # For NEVER the verified certificate shows a scenario without a winner at the smallest consistent k, and
    # at every larger k that scenario remains one.
    if _proven_winner(race, certificate) != found.winner:
        raise InternalError(f"the certificate for k = {found.evidence_k} does not prove the winner named")


def _proven_winner(race: Race, certificate: Certificate) -> str | None:
    if certificate.verdict is Verdict.A_PROVEN:
        return race.query.first
    if certificate.verdict is Verdict.B_PROVEN:
        return race.query.second
    return None


def _check_counterexample(race: Race, sync_id: str, found: Threshold) -> None:
    counterexample, k = found.counterexample, found.k
    # _check_parts lets a counterexample through only together with k.
    if counterexample is None or k is None:
        return
    if counterexample.k != k + 1:
        raise InternalError(f"the counterexample is at k = {counterexample.k} instead of k = {k + 1}")
    rejection = verify_scenario(race.with_sync_limit(sync_id, counterexample.k), counterexample.scenario)
    if rejection is not None:
        raise _rejected(f"the counterexample for k = {counterexample.k}", rejection)
    times = counterexample.scenario.times
    gap = times[race.query.second] - times[race.query.first]
    if counterexample.gap != gap:
        raise InternalError(f"the counterexample claims gap {counterexample.gap}, but its scenario has {gap}")
    # _check_winner has made sure that the winner is one of the two events of the query.
    wins = gap > 0 if found.winner == race.query.first else gap < 0
    if wins:
        raise InternalError(f"the winner wins in the counterexample, whose gap is {gap}")


def _checked_conflict_below(race: Race, sync_id: str, found: Threshold) -> ConflictCertificate | None:
    """The certificate of the conflict below the smallest consistent k, after checking that this k has a
    scenario and the one below it has none: since a larger k only adds scenarios, nothing smaller is
    consistent."""
    smallest, scenario = found.smallest_consistent_k, found.smallest_consistent_scenario
    if smallest is None:
        if scenario is not None or found.conflict_below is not None:
            raise InternalError("an inconsistent answer comes with evidence of consistency")
        return None
    if scenario is None:
        raise InternalError(f"the smallest consistent k = {smallest} comes without a scenario")
    rejection = verify_scenario(race.with_sync_limit(sync_id, smallest), scenario)
    if rejection is not None:
        raise _rejected(f"the scenario for the smallest consistent k = {smallest}", rejection)
    if smallest == 0:
        if found.conflict_below is not None:
            raise InternalError("the smallest consistent k = 0 comes with a conflict below it")
        return None
    if found.conflict_below is None:
        raise InternalError(f"the smallest consistent k = {smallest} comes without a conflict below it")
    require_exact(found.conflict_below, Conflict, "the conflict below the smallest consistent k")
    certificate = ConflictCertificate(race.query, found.conflict_below.chain)
    _check_verified(race, sync_id, smallest - 1, certificate, "conflict")
    return certificate
