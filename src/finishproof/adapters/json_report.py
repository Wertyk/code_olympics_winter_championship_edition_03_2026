"""One ASCII JSON document per answer, in the field order of section 8."""

from __future__ import annotations

import json

from finishproof.adapters.certificate_json import certificate_document, scenario_document
from finishproof.application.assumption import Assumption
from finishproof.application.audit import AuditReport
from finishproof.application.threshold import ThresholdReport
from finishproof.application.verify import VerifyReport


def _assume(assumption: Assumption | None) -> dict[str, object] | None:
    if assumption is None:
        return None
    return {"sync": assumption.sync, "k": assumption.k}


def audit(report: AuditReport) -> str:
    certificate = report.certificate
    gap = report.gap
    return json.dumps({
        "verdict": report.verdict.value,
        "a": certificate.query.first,
        "b": certificate.query.second,
        "gap": None if gap is None else [gap.lo, gap.hi],
        "possible": [outcome.value for outcome in report.possible],
        "recorded_lead": report.recorded_lead,
        "assume": _assume(report.assumption),
        "certificate": certificate_document(certificate),
    })


def verify(report: VerifyReport) -> str:
    rejection = report.rejection
    return json.dumps({
        "result": "VERIFIED" if report.verified else "REJECTED",
        "verdict": report.verdict.value,
        "a": report.query.first,
        "b": report.query.second,
        "reason": None if rejection is None else rejection.reason.value,
        "detail": None if rejection is None else rejection.detail,
        "assume": _assume(report.assumption),
    })


def threshold(report: ThresholdReport) -> str:
    counter = report.counterexample
    scenario = report.smallest_consistent_scenario
    conflict = report.conflict_below
    return json.dumps({
        "sync": report.sync,
        "result": report.result.value,
        "winner": report.winner,
        "k": report.k,
        "smallest_consistent_k": report.smallest_consistent_k,
        "certificate_k": report.certificate_k,
        "certificate": certificate_document(report.certificate),
        "counterexample": None if counter is None else {
            "k": counter.k,
            "gap": counter.gap,
            "scenario": scenario_document(counter.scenario),
        },
        "smallest_consistent_scenario": None if scenario is None else scenario_document(scenario),
        "conflict_below": None if conflict is None else certificate_document(conflict),
    })
