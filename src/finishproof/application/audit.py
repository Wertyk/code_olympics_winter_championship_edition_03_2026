"""The audit of a race: the certificate of its verdict, and what is reported besides it."""

from __future__ import annotations

from dataclasses import dataclass

from finishproof.domain.certificate import Certificate, ProvenCertificate
from finishproof.domain.certify import certify
from finishproof.domain.model import Interval, Race, Verdict
from finishproof.domain.solver import solve
from finishproof.domain.verdict import Outcome, possible_outcomes


@dataclass(frozen=True, slots=True)
class AuditReport:
    """The certificate holds the verdict, the bounds of the gap and the evidence for them.

    `recorded_lead` is the reading of the second event of the query minus the reading of the first, or None
    unless each of the two events has exactly one observation.
    """

    certificate: Certificate
    recorded_lead: int | None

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


def audit(race: Race) -> AuditReport:
    return AuditReport(certify(race, solve(race)), _recorded_lead(race))


def _recorded_lead(race: Race) -> int | None:
    # What the scoreboard shows. It is computed apart from the solver so that it cannot sway the verdict.
    first = [one.reading for one in race.observations if one.event == race.query.first]
    second = [one.reading for one in race.observations if one.event == race.query.second]
    if len(first) != 1 or len(second) != 1:
        return None
    return second[0] - first[0]
