"""Certificates as JSON text in the shape of SPEC.md section 5.

The reader checks stages 1 to 3 of section 3.3. Checking a claim against the race belongs to the verifier.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
from collections.abc import Sequence
from contextlib import suppress
from typing import BinaryIO

from finishproof.adapters.input_error import ErrorCode, InputError, JsonPath
from finishproof.adapters.json_values import (
    VERSION,
    check_version,
    fields,
    identifier,
    integer,
    json_list,
    json_object,
    member,
    word,
)
from finishproof.adapters.race_json import read_race
from finishproof.adapters.strict_json import STANDARD_INPUT, FileName, JsonValue, parse_json, read_input
from finishproof.domain.certificate import (
    Certificate,
    Chains,
    ConflictCertificate,
    ProvenCertificate,
    Scenarios,
)
from finishproof.domain.model import (
    Interval,
    MeasurementKind,
    Query,
    Race,
    Scenario,
    Side,
    Step,
    Verdict,
)

CERTIFICATE_FILE_LIMIT = 262_144
LARGEST_CERTIFICATE_NUMBER = 10_000_000_000_000

# The fields of each object in the order of section 5, which is also the order in which they are written.
_PROVEN_FIELDS = ("version", "query", "verdict", "gap", "chains", "scenarios")
_CONFLICT_FIELDS = ("version", "query", "verdict", "conflict")
_CHAINS_FIELDS = ("lower", "upper")
_SCENARIOS_FIELDS = ("lower", "upper", "tie")
_SCENARIO_FIELDS = ("corrections", "times")
_STEP_FIELDS = ("kind", "id", "side")

# Writing


def write_certificate(name: str, race_name: str, certificate: Certificate) -> None:
    """Replace the target only after a complete certificate has been written and closed."""
    data = certificate_to_json(certificate).encode("ascii")
    try:
        _check_target(name, race_name)
        directory = os.path.realpath(os.path.dirname(name) or ".", strict=True)
        temporary = tempfile.NamedTemporaryFile(dir=directory, delete=False)
        try:
            with temporary:
                temporary.write(data)
            os.replace(temporary.name, name)
        except BaseException:
            with suppress(OSError):
                os.unlink(temporary.name)
            raise
    except InputError:
        raise
    except (OSError, ValueError):
        raise InputError(ErrorCode.IO, name, "cannot write the certificate") from None


def _check_target(name: str, race_name: str) -> None:
    try:
        target = os.stat(name)
    except FileNotFoundError:
        return
    # Compare file identities so links, alternate spellings and redirected stdin count too.
    source = os.fstat(sys.stdin.fileno()) if race_name == STANDARD_INPUT else os.stat(race_name)
    if os.path.samestat(target, source):
        raise InputError(ErrorCode.IO, name, "cannot replace the race file")
    if not stat.S_ISREG(target.st_mode):
        raise InputError(ErrorCode.IO, name, "expected a regular file")


def certificate_to_json(certificate: Certificate) -> str:
    """The certificate as ASCII JSON, indented by two spaces, with a newline at the end."""
    return json.dumps(certificate_document(certificate), indent=2, ensure_ascii=True) + "\n"


def certificate_document(certificate: Certificate) -> dict[str, object]:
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
            "lower": scenario_document(scenarios.lower),
            "upper": scenario_document(scenarios.upper),
            "tie": None if scenarios.tie is None else scenario_document(scenarios.tie),
        },
    }


def _written_steps(steps: Sequence[Step]) -> list[dict[str, str]]:
    return [{"kind": step.kind.value, "id": step.id, "side": step.side.value} for step in steps]


def scenario_document(scenario: Scenario) -> dict[str, dict[str, int]]:
    return {"corrections": dict(scenario.corrections), "times": dict(scenario.times)}


# Reading


def read_verification_inputs(
    race_name: FileName, certificate_name: FileName, stdin: BinaryIO | None = None
) -> tuple[Race, Certificate]:
    """Finish all four stages for the race before opening the certificate."""
    race = read_race(race_name, stdin)
    return race, read_certificate(certificate_name, stdin)


def read_certificate(name: FileName, stdin: BinaryIO | None = None) -> Certificate:
    """The certificate in the file, or in standard input when the name is "-"."""
    return certificate_from_bytes(read_input(name, CERTIFICATE_FILE_LIMIT, stdin), name)


def certificate_from_bytes(data: bytes, name: FileName) -> Certificate:
    """The certificate in the content of the file `name`, or InputError for the first fault."""
    return certificate_from_document(parse_json(data, name, CERTIFICATE_FILE_LIMIT))


def certificate_from_json(text: str) -> Certificate:
    """Read in-memory text with the same byte limit and encoding checks as a file."""
    # A raw surrogate becomes invalid UTF-8, so the common reader reports it after checking the size.
    data = text[: CERTIFICATE_FILE_LIMIT + 1].encode("utf-8", errors="surrogatepass")
    return certificate_from_bytes(data, "<string>")


def certificate_from_document(document: JsonValue) -> Certificate:
    """The certificate that decoded JSON values describe, or InputError for the first fault of stage 3.

    The version is looked at first, so that a certificate of a future version is reported as such. The
    verdict comes next, because it decides which fields the certificate has.
    """
    top = json_object(document, ())
    check_version(top, LARGEST_CERTIFICATE_NUMBER)
    verdict = word(member(top, "verdict", ()), ("verdict",), Verdict)
    if verdict is Verdict.INCONSISTENT:
        fields(top, (), _CONFLICT_FIELDS)
        return ConflictCertificate(_query(top["query"]), _steps(top["conflict"], ("conflict",)))
    fields(top, (), _PROVEN_FIELDS)
    return ProvenCertificate(
        query=_query(top["query"]),
        verdict=verdict,
        gap=_gap(top["gap"]),
        chains=_chains(top["chains"]),
        scenarios=_scenarios(top["scenarios"]),
    )


def _number(value: JsonValue, location: JsonPath) -> int:
    return integer(value, location, LARGEST_CERTIFICATE_NUMBER)


def _query(value: JsonValue) -> Query:
    first, second = json_list(value, ("query",), length=2)
    return Query(identifier(first, ("query", 0)), identifier(second, ("query", 1)))


def _gap(value: JsonValue) -> Interval:
    lower, upper = json_list(value, ("gap",), length=2)
    return Interval(_number(lower, ("gap", 0)), _number(upper, ("gap", 1)))


def _chains(value: JsonValue) -> Chains:
    chains = fields(value, ("chains",), _CHAINS_FIELDS)
    return Chains(
        lower=_steps(chains["lower"], ("chains", "lower")),
        upper=_steps(chains["upper"], ("chains", "upper")),
    )


def _steps(value: JsonValue, location: JsonPath) -> tuple[Step, ...]:
    return tuple(_step(one, (*location, index)) for index, one in enumerate(json_list(value, location)))


def _step(value: JsonValue, location: JsonPath) -> Step:
    step = fields(value, location, _STEP_FIELDS)
    return Step(
        kind=word(step["kind"], (*location, "kind"), MeasurementKind),
        id=identifier(step["id"], (*location, "id")),
        side=word(step["side"], (*location, "side"), Side),
    )


def _scenarios(value: JsonValue) -> Scenarios:
    scenarios = fields(value, ("scenarios",), _SCENARIOS_FIELDS)
    tie = scenarios["tie"]
    return Scenarios(
        lower=_scenario(scenarios["lower"], ("scenarios", "lower")),
        upper=_scenario(scenarios["upper"], ("scenarios", "upper")),
        tie=None if tie is None else _scenario(tie, ("scenarios", "tie")),
    )


def _scenario(value: JsonValue, location: JsonPath) -> Scenario:
    scenario = fields(value, location, _SCENARIO_FIELDS)
    return Scenario(
        _values(scenario["corrections"], (*location, "corrections")),
        _values(scenario["times"], (*location, "times")),
    )


def _values(value: JsonValue, location: JsonPath) -> dict[str, int]:
    # Whether a well-formed identifier belongs in the scenario depends on the race.
    values: dict[str, int] = {}
    for name, number in json_object(value, location).items():
        path = (*location, name)
        key = identifier(name, path)
        values[key] = _number(number, path)
    return values
