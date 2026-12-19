"""The audit of a race: the certificate of its verdict, and what is reported besides it.

The audit passes its certificate to the verifier before it returns, so that no verdict leaves it that its
own evidence does not prove (SPEC.md section 5.4). The solver is a parameter, so that a test can pass a
broken one.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from finishproof.application.assumption import Assumption, assumed
from finishproof.domain.certificate import Certificate, ProvenCertificate
from finishproof.domain.certify import certify
from finishproof.domain.model import Interval, Race, Verdict
from finishproof.domain.solver import Conflict, Solution, solve
from finishproof.domain.verdict import Outcome, possible_outcomes
from finishproof.domain.verifier import Rejection, verify

Solver = Callable[[Race], Solution | Conflict]


class InternalError(Exception):
    """The program failed its own check, which is never expected. `rejection` is set when the verifier found
    the fault."""

    def __init__(self, explanation: str, rejection: Rejection | None = None) -> None:
        super().__init__(explanation)
        self.explanation = explanation
        self.rejection = rejection


@dataclass(frozen=True, slots=True)
class AuditReport:
    """The certificate holds the verdict, the bounds of the gap and the evidence for them.

    `recorded_lead` is the reading of the second event of the query minus the reading of the first, or None
    unless each of the two events has exactly one observation. `assumption` is the one the race was audited
    under, if any.
    """

    certificate: Certificate
    recorded_lead: int | None
    assumption: Assumption | None = None

    @property
    def verdict(self) -> Verdict:
        return self.certificate.verdict

    @property
    def gap(self) -> Interval | None:
        """From the lower to the upper bound, or None exactly when the race is inconsistent."""
        return self.certificate.gap if isinstance(self.certificate, ProvenCertificate) else None

    @property
    def possible(self) -> tuple[Outcome, ...]:
        return possible_outcomes(self.verdict)


def audit(race: Race, assumption: Assumption | None = None, *, solver: Solver = solve) -> AuditReport:
    """The audit of the race, with the range of a sync replaced if there is an assumption.

    InternalError if the verifier rejects the certificate; UnknownSyncError if the assumption names a sync
    that the race does not have.
    """
    audited = assumed(race, assumption)
    certificate = _certificate(audited, solver)
    rejection = verify(audited, certificate)
    if rejection is not None:
        reason, detail = rejection.reason.value, rejection.detail
        raise InternalError(f"the certificate of the audit was rejected: {reason}: {detail}", rejection)
    return AuditReport(certificate, _recorded_lead(audited), assumption)


def _certificate(race: Race, solver: Solver) -> Certificate:
    outcome = solver(race)
    try:
        return certify(race, outcome)
    except ValueError as error:
        # Bounds that cross have no verdict, so no certificate can be written for the verifier to reject.
        raise InternalError(f"the solver gave bounds without a verdict: {error}") from error


def _recorded_lead(race: Race) -> int | None:
    # What the scoreboard shows. It is computed apart from the solver so that it cannot sway the verdict.
    first = [one.reading for one in race.observations if one.event == race.query.first]
    second = [one.reading for one in race.observations if one.event == race.query.second]
    if len(first) != 1 or len(second) != 1:
        return None
    return second[0] - first[0]
