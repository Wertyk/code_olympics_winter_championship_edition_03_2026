"""The use case verify: does a certificate prove its verdict for a race, possibly under an assumption?"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from finishproof.application.assumption import Assumption, assumed
from finishproof.domain.certificate import Certificate
from finishproof.domain.model import Query, Race, Verdict
from finishproof.domain.verifier import Rejection
from finishproof.domain.verifier import verify as check


class CertificateReader(Protocol):
    def __call__(self) -> Certificate: ...


@dataclass(frozen=True, slots=True)
class VerifyReport:
    """The verdict and query belong to the certificate, even when it answers the wrong question."""

    verdict: Verdict
    query: Query
    rejection: Rejection | None
    assumption: Assumption | None

    @property
    def verified(self) -> bool:
        return self.rejection is None


def verify(race: Race, certificate: Certificate, assumption: Assumption | None = None) -> VerifyReport:
    """Check the certificate against the race, with the range of a sync replaced if there is an assumption.

    UnknownSyncError if the assumption names a sync that the race does not have.
    """
    return verify_from(race, lambda: certificate, assumption)


def verify_from(
    race: Race, read_certificate: CertificateReader, assumption: Assumption | None = None
) -> VerifyReport:
    """Resolve the assumption before the certificate reader can open a file or consume stdin."""
    effective = assumed(race, assumption)
    certificate = read_certificate()
    rejection = check(effective, certificate)
    return VerifyReport(certificate.verdict, certificate.query, rejection, assumption)
