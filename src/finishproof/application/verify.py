"""The use case verify: does a certificate prove its verdict for a race, possibly under an assumption?"""

from __future__ import annotations

from dataclasses import dataclass

from finishproof.application.assumption import Assumption, assumed
from finishproof.domain.certificate import Certificate
from finishproof.domain.model import Race, Verdict
from finishproof.domain.verifier import Rejection
from finishproof.domain.verifier import verify as check


@dataclass(frozen=True, slots=True)
class VerifyReport:
    """`verdict` is the one that the certificate claims, whether or not it was verified."""

    verdict: Verdict
    rejection: Rejection | None
    assumption: Assumption | None

    @property
    def verified(self) -> bool:
        return self.rejection is None


def verify(race: Race, certificate: Certificate, assumption: Assumption | None = None) -> VerifyReport:
    """Check the certificate against the race, with the range of a sync replaced if there is an assumption.

    UnknownSyncError if the assumption names a sync that the race does not have.
    """
    rejection = check(assumed(race, assumption), certificate)
    return VerifyReport(certificate.verdict, rejection, assumption)
