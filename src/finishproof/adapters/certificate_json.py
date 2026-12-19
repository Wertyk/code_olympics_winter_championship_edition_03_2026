"""Certificates as JSON text in the shape of SPEC.md section 5.

Reading has two steps: decoding the text into JSON values, and building the certificate from them. Only the
second checks the shape of section 5, so that a stricter decoder can take the place of the first.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from enum import Enum
from typing import TypeVar

from finishproof.domain.certificate import (
    Certificate,
    Chains,
    ConflictCertificate,
    ProvenCertificate,
    Scenarios,
)
from finishproof.domain.model import (
    Interval,
    Location,
    MeasurementKind,
    Query,
    Scenario,
    Side,
    Step,
    Verdict,
)

VERSION = 1

# The fields of each object in the order of section 5, which is also the order in which they are written.
_PROVEN_FIELDS = ("version", "query", "verdict", "gap", "chains", "scenarios")
_CONFLICT_FIELDS = ("version", "query", "verdict", "conflict")
_CHAINS_FIELDS = ("lower", "upper")
_SCENARIOS_FIELDS = ("lower", "upper", "tie")
_SCENARIO_FIELDS = ("corrections", "times")
_STEP_FIELDS = ("kind", "id", "side")

_Word = TypeVar("_Word", bound=Enum)


class CertificateShapeError(ValueError):
    """The JSON values do not have the shape of a certificate. `location` is the path to the first value that
    breaks it, such as ("chains", "lower", 0, "side").

    The explanation never quotes the input, so whoever prints it decides how input text is escaped.
    """

    def __init__(self, location: Location, explanation: str) -> None:
        super().__init__(explanation)
        self.location = location
        self.explanation = explanation


# Writing


def certificate_to_json(certificate: Certificate) -> str:
    """The certificate as ASCII JSON, indented by two spaces, with a newline at the end."""
    return json.dumps(_document(certificate), indent=2, ensure_ascii=True) + "\n"


def _document(certificate: Certificate) -> dict[str, object]:
    head: dict[str, object] = {
        "version": VERSION,
        "query": [certificate.query.first, certificate.query.second],
        "verdict": certificate.verdict.value,
    }
    if isinstance(certificate, ConflictCertificate):
        return {**head, "conflict": _written_steps(certificate.conflict)}
    scenarios = certificate.scenarios
    return {
        **head,
        "gap": [certificate.gap.lo, certificate.gap.hi],
        "chains": {
            "lower": _written_steps(certificate.chains.lower),
            "upper": _written_steps(certificate.chains.upper),
        },
        "scenarios": {
            "lower": _written_scenario(scenarios.lower),
            "upper": _written_scenario(scenarios.upper),
            "tie": None if scenarios.tie is None else _written_scenario(scenarios.tie),
        },
    }


def _written_steps(steps: Sequence[Step]) -> list[dict[str, str]]:
    return [{"kind": step.kind.value, "id": step.id, "side": step.side.value} for step in steps]


def _written_scenario(scenario: Scenario) -> dict[str, dict[str, int]]:
    return {"corrections": dict(scenario.corrections), "times": dict(scenario.times)}


# Reading


def certificate_from_json(text: str) -> Certificate:
    """The certificate in the text; ValueError if the text is not JSON or not shaped as a certificate."""
    return certificate_from_document(_decode(text))


def _decode(text: str) -> object:
    try:
        return json.loads(text)
    except RecursionError:
        # The decoder of the standard library descends once for every level of nesting.
        raise ValueError("the JSON is nested too deeply to be decoded") from None


def certificate_from_document(document: object) -> Certificate:
    """The certificate that decoded JSON values describe; CertificateShapeError if they have another shape.

    The version is looked at first, so that a certificate of a future version is reported as such. The
    verdict comes next, because it decides which fields the certificate has.
    """
    top = _object(document, ())
    _version(_member(top, "version", ()), ("version",))
    verdict = _word(_member(top, "verdict", ()), ("verdict",), Verdict)
    if verdict is Verdict.INCONSISTENT:
        _fields(top, (), _CONFLICT_FIELDS)
        return ConflictCertificate(_query(top["query"]), _steps(top["conflict"], ("conflict",)))
    _fields(top, (), _PROVEN_FIELDS)
    return ProvenCertificate(
        query=_query(top["query"]),
        verdict=verdict,
        gap=_gap(top["gap"]),
        chains=_chains(top["chains"]),
        scenarios=_scenarios(top["scenarios"]),
    )


def _version(value: object, location: Location) -> None:
    if _integer(value, location) != VERSION:
        raise CertificateShapeError(location, "unsupported version")


def _query(value: object) -> Query:
    first, second = _list(value, ("query",), length=2)
    return Query(_string(first, ("query", 0)), _string(second, ("query", 1)))


def _gap(value: object) -> Interval:
    lower, upper = _list(value, ("gap",), length=2)
    return Interval(_integer(lower, ("gap", 0)), _integer(upper, ("gap", 1)))


def _chains(value: object) -> Chains:
    chains = _fields(value, ("chains",), _CHAINS_FIELDS)
    return Chains(
        lower=_steps(chains["lower"], ("chains", "lower")),
        upper=_steps(chains["upper"], ("chains", "upper")),
    )


def _steps(value: object, location: Location) -> tuple[Step, ...]:
    return tuple(_step(one, (*location, index)) for index, one in enumerate(_list(value, location)))


def _step(value: object, location: Location) -> Step:
    step = _fields(value, location, _STEP_FIELDS)
    return Step(
        kind=_word(step["kind"], (*location, "kind"), MeasurementKind),
        id=_string(step["id"], (*location, "id")),
        side=_word(step["side"], (*location, "side"), Side),
    )


def _scenarios(value: object) -> Scenarios:
    scenarios = _fields(value, ("scenarios",), _SCENARIOS_FIELDS)
    tie = scenarios["tie"]
    return Scenarios(
        lower=_scenario(scenarios["lower"], ("scenarios", "lower")),
        upper=_scenario(scenarios["upper"], ("scenarios", "upper")),
        tie=None if tie is None else _scenario(tie, ("scenarios", "tie")),
    )


def _scenario(value: object, location: Location) -> Scenario:
    # The names in corrections and times are identifiers, not fields: which ones belong there depends on the
    # race, so the verifier judges them.
    scenario = _fields(value, location, _SCENARIO_FIELDS)
    return Scenario(
        _values(scenario["corrections"], (*location, "corrections")),
        _values(scenario["times"], (*location, "times")),
    )


def _values(value: object, location: Location) -> dict[str, int]:
    named = _object(value, location)
    return {name: _integer(number, (*location, name)) for name, number in named.items()}


# JSON types


def _object(value: object, location: Location) -> Mapping[str, object]:
    if not isinstance(value, dict):
        raise CertificateShapeError(location, "expected an object")
    return value


def _member(value: Mapping[str, object], name: str, location: Location) -> object:
    if name not in value:
        raise CertificateShapeError((*location, name), "required field is missing")
    return value[name]


def _fields(value: object, location: Location, fields: tuple[str, ...]) -> Mapping[str, object]:
    """The object, which must have exactly these fields. A missing one is reported before an unknown one."""
    found = _object(value, location)
    for name in fields:
        _member(found, name, location)
    for name in found:
        if name not in fields:
            raise CertificateShapeError((*location, name), "unknown field")
    return found


def _list(value: object, location: Location, length: int | None = None) -> list[object]:
    if not isinstance(value, list):
        raise CertificateShapeError(location, "expected a list")
    if length is not None and len(value) != length:
        raise CertificateShapeError(location, f"expected a list of {length} values")
    return value


def _string(value: object, location: Location) -> str:
    if not isinstance(value, str):
        raise CertificateShapeError(location, "expected a string")
    return value


def _integer(value: object, location: Location) -> int:
    # true and false arrive as bool, which Python counts as int; a fraction or an exponent arrives as float.
    if type(value) is not int:
        raise CertificateShapeError(location, "expected an integer")
    return value


def _word(value: object, location: Location, words: type[_Word]) -> _Word:
    text = _string(value, location)
    for word in words:
        if word.value == text:
            return word
    raise CertificateShapeError(location, "not one of the allowed words")
