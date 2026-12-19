"""The certificate of what the solver found for a race.

It lives apart from the certificate types, which the verifier reads, because it needs the solver and the
verdict table, which the verifier must not reach.
"""

from __future__ import annotations

from finishproof.domain.certificate import (
    Certificate,
    Chains,
    ConflictCertificate,
    ProvenCertificate,
    Scenarios,
)
from finishproof.domain.model import Interval, Race
from finishproof.domain.solver import Conflict, Solution
from finishproof.domain.verdict import classify


def certify(race: Race, outcome: Solution | Conflict) -> Certificate:
    """The certificate of SPEC.md section 5 for the outcome that the solver found for this race."""
    if isinstance(outcome, Conflict):
        return ConflictCertificate(race.query, outcome.chain)
    return ProvenCertificate(
        query=race.query,
        verdict=classify(outcome.lower, outcome.upper),
        gap=Interval(outcome.lower, outcome.upper),
        chains=Chains(lower=outcome.lower_chain, upper=outcome.upper_chain),
        scenarios=Scenarios(
            lower=outcome.lower_scenario, upper=outcome.upper_scenario, tie=outcome.tie_scenario
        ),
    )
