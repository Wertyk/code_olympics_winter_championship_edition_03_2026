"""The certificate of SPEC.md section 5: a verdict with evidence that can be checked against the race alone.

The types hold whatever a certificate says, true or not, because a forged certificate must reach the
verifier to be rejected there. Only the shape is fixed: every part has exactly its type, and the verdict
decides which of the two variants applies. None of the types is meant to be subclassed, and whoever reads
a certificate tells the variants apart by `type(...) is`, so that a derived class cannot pass for one of
them. This module imports nothing from the solver side, so the verifier can use it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import final

from finishproof.domain.model import Interval, Query, Scenario, Step, Verdict, require_exact


@final
@dataclass(frozen=True, slots=True)
class Chains:
    """`upper` claims a path from T(A) to T(B) of weight upper, `lower` a path from T(B) to T(A) of weight
    -lower."""

    lower: tuple[Step, ...]
    upper: tuple[Step, ...]

    def __post_init__(self) -> None:
        # A list handed in could be changed later; a tuple cannot.
        object.__setattr__(self, "lower", _steps(self.lower))
        object.__setattr__(self, "upper", _steps(self.upper))


def _steps(steps: Iterable[Step]) -> tuple[Step, ...]:
    kept = tuple(steps)
    for step in kept:
        require_exact(step, Step, "a step")
    return kept


@final
@dataclass(frozen=True, slots=True)
class Scenarios:
    """Claimed to reach the lower bound, the upper bound and, where one is possible, a tie."""

    lower: Scenario
    upper: Scenario
    tie: Scenario | None

    def __post_init__(self) -> None:
        require_exact(self.lower, Scenario, "the lower scenario")
        require_exact(self.upper, Scenario, "the upper scenario")
        if self.tie is not None:
            require_exact(self.tie, Scenario, "the tie scenario")


@final
@dataclass(frozen=True, slots=True)
class ProvenCertificate:
    """The certificate of a consistent race, section 5.2."""

    query: Query
    verdict: Verdict
    gap: Interval
    chains: Chains
    scenarios: Scenarios

    def __post_init__(self) -> None:
        require_exact(self.query, Query, "the query of a certificate")
        require_exact(self.verdict, Verdict, "the verdict of a certificate")
        require_exact(self.gap, Interval, "the gap of a certificate")
        require_exact(self.chains, Chains, "the chains of a certificate")
        require_exact(self.scenarios, Scenarios, "the scenarios of a certificate")
        if self.verdict is Verdict.INCONSISTENT:
            raise ValueError("the certificate of an inconsistent race has a conflict instead of bounds")


@final
@dataclass(frozen=True, slots=True)
class ConflictCertificate:
    """The certificate of an inconsistent race, section 5.3. `conflict` claims a closed path of negative
    weight."""

    query: Query
    conflict: tuple[Step, ...]

    def __post_init__(self) -> None:
        require_exact(self.query, Query, "the query of a certificate")
        object.__setattr__(self, "conflict", _steps(self.conflict))

    @property
    def verdict(self) -> Verdict:
        return Verdict.INCONSISTENT


Certificate = ProvenCertificate | ConflictCertificate
