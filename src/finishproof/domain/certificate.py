"""The certificate of SPEC.md section 5: a verdict with evidence that can be checked against the race alone.

The types are plain data and hold whatever a certificate says, true or not, because a forged certificate
must reach the verifier to be rejected there. Only the shape is fixed: the verdict decides which of the
two variants applies. This module imports nothing from the solver side, so the verifier can use it.
"""

from __future__ import annotations

from dataclasses import dataclass

from finishproof.domain.model import Interval, Query, Scenario, Step, Verdict


@dataclass(frozen=True, slots=True)
class Chains:
    """`upper` claims a path from T(A) to T(B) of weight upper, `lower` a path from T(B) to T(A) of weight
    -lower."""

    lower: tuple[Step, ...]
    upper: tuple[Step, ...]

    def __post_init__(self) -> None:
        # A list handed in could be changed later; a tuple cannot.
        object.__setattr__(self, "lower", tuple(self.lower))
        object.__setattr__(self, "upper", tuple(self.upper))


@dataclass(frozen=True, slots=True)
class Scenarios:
    """Claimed to reach the lower bound, the upper bound and, where one is possible, a tie."""

    lower: Scenario
    upper: Scenario
    tie: Scenario | None


@dataclass(frozen=True, slots=True)
class ProvenCertificate:
    """The certificate of a consistent race, section 5.2."""

    query: Query
    verdict: Verdict
    gap: Interval
    chains: Chains
    scenarios: Scenarios

    def __post_init__(self) -> None:
        if self.verdict is Verdict.INCONSISTENT:
            raise ValueError("the certificate of an inconsistent race has a conflict instead of bounds")


@dataclass(frozen=True, slots=True)
class ConflictCertificate:
    """The certificate of an inconsistent race, section 5.3. `conflict` claims a closed path of negative
    weight."""

    query: Query
    conflict: tuple[Step, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "conflict", tuple(self.conflict))

    @property
    def verdict(self) -> Verdict:
        return Verdict.INCONSISTENT


Certificate = ProvenCertificate | ConflictCertificate
