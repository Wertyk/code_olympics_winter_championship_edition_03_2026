"""Plain text views of the checked reports. All times and weights are in milliseconds."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from textwrap import fill

from finishproof.application.assumption import Assumption, assumed
from finishproof.application.audit import AuditReport
from finishproof.application.threshold import ThresholdReport
from finishproof.application.verify import VerifyReport
from finishproof.domain.certificate import ConflictCertificate, ProvenCertificate
from finishproof.domain.constraints import Edge, Node, NodeKind, edges_of
from finishproof.domain.model import (
    Interval, MeasurementKind, Observation, Query, Race, Scenario, Side, Step, Verdict,
)
from finishproof.domain.threshold import ThresholdResult
from finishproof.domain.verdict import Outcome

WIDTH = 80
STEP_WIDTH = 27
Key = tuple[MeasurementKind | NodeKind, str]


def _node_key(node: Node) -> Key:
    # A clock step and its correction refer to the same clock. An event can have the same spelling.
    kind = MeasurementKind.CLOCK if node.kind is NodeKind.CORRECTION else node.kind
    return kind, node.name


class _Labels:
    """One key for the whole report. No identifier can start with '#'."""

    def __init__(self, query: Query, assumption: Assumption | None = None) -> None:
        self.query = query
        self.assumption = assumption
        self.aliases: dict[Key, str] = {}

    def name(self, key: Key) -> str:
        return self.aliases.get(key, key[1])

    def event(self, name: str) -> str:
        return self.name((NodeKind.TIME, name))

    def shown_query(self) -> Query:
        return Query(self.event(self.query.first), self.event(self.query.second))

    def shorten_query(self) -> None:
        self.aliases[NodeKind.TIME, self.query.first] = "#A"
        self.aliases[NodeKind.TIME, self.query.second] = "#B"

    def shorten(self, edge: Edge, limit: int) -> None:
        for key in ((edge.step.kind, edge.step.id), _node_key(edge.start), _node_key(edge.end)):
            kind, name = key
            if len(name) <= limit or key in self.aliases:
                continue
            if kind is NodeKind.TIME and name in (self.query.first, self.query.second):
                self.shorten_query()
            elif kind is MeasurementKind.SYNC and self.assumption and name == self.assumption.sync:
                self.aliases[key] = "#S"
            else:
                self.aliases[key] = f"#{len(self.aliases) + 1}"


def _wrapped(line: str) -> str:
    if len(line) <= WIDTH:
        return line
    return fill(line, WIDTH, subsequent_indent="    ", break_on_hyphens=False)


def _text(lines: Iterable[str]) -> str:
    return "\n".join(_wrapped(line) for paragraph in lines for line in paragraph.split("\n"))


def _with_assumption(
    assumption: Assumption | None, lines: list[str], aliases: dict[Key, str] | None = None
) -> str:
    if aliases is None:
        aliases = {}
    prefix: list[str] = []
    if assumption is not None:
        sync, k = assumption.sync, assumption.k
        key = (MeasurementKind.SYNC, sync)
        if len(f"Assume sync {sync} holds within {k} ms.") > WIDTH:
            aliases[key] = "#S"
        prefix.append(f"Assume sync {aliases.get(key, sync)} holds within {k} ms.")
    prefix.append(lines[0])
    prefix.extend(f"  {label} = {name}" for (_, name), label in aliases.items())
    return _text([*prefix, *lines[1:]])


def _gap(gap: Interval) -> str:
    return f"[{gap.lo}, {gap.hi}] ms"


def _outcome(query: Query, outcome: Outcome) -> str:
    if outcome is Outcome.TIE:
        return "tie"
    name = query.first if outcome is Outcome.A else query.second
    return f"{name} wins"


def _lead(query: Query, lead: int) -> str:
    if lead == 0:
        return "Recorded lead    0 ms (tie)"
    leader = query.first if lead > 0 else query.second
    return f"Recorded lead    {leader} by {abs(lead)} ms"


def audit(report: AuditReport, race: Race) -> str:
    certificate = report.certificate
    labels = _Labels(certificate.query, report.assumption)
    if isinstance(certificate, ConflictCertificate):
        lines = [f"{report.verdict.value}  No scenario fits all measurements: they contradict each other."]
        lines.extend(_conflict(certificate, assumed(race, report.assumption), labels))
    else:
        summary = _summary(report, certificate.gap, certificate.query)
        if any(len(line) > WIDTH for line in summary):
            labels.shorten_query()
        if len(report.possible) > 1:
            evidence = list(_scenarios(certificate, labels, report.possible, race))
        else:
            evidence = list(_proof(certificate, assumed(race, report.assumption), labels))
        # A chain can need shorter names even when the summary fits.
        if labels.aliases:
            summary = _summary(report, certificate.gap, labels.shown_query())
        lines = [_headline(report, certificate.query), *summary, "", *evidence]
    return _with_assumption(report.assumption, lines, labels.aliases)


def _headline(report: AuditReport, query: Query) -> str:
    prefix = f"{report.verdict.value}  "
    sentence = _explanation(report, query)
    # Two full-length identifiers leave room for the outcome but little else.
    if _wrapped(prefix + sentence).count("\n") > 1:
        if report.verdict is Verdict.TIE_PROVEN:
            sentence = f"{query.first} and {query.second} tied."
        elif report.verdict is Verdict.UNDECIDED:
            sentence = f"{query.first} or {query.second} could win."
    return prefix + sentence


def _explanation(report: AuditReport, query: Query) -> str:
    verdict = report.verdict
    a, b = query.first, query.second
    if verdict is Verdict.TIE_PROVEN:
        return f"{a} and {b} tied: every scenario that fits the measurements says so."
    if verdict in (Verdict.A_PROVEN, Verdict.B_PROVEN):
        winner = a if verdict is Verdict.A_PROVEN else b
        return f"{winner} won: every scenario that fits the measurements says so."
    if verdict in (Verdict.A_OR_TIE, Verdict.B_OR_TIE):
        unbeaten = a if verdict is Verdict.A_OR_TIE else b
        return f"{unbeaten} did not lose, but a tie is possible."
    lead = report.recorded_lead
    if not lead:
        return f"{a}, {b} or a tie: the measurements allow all three."
    leader, other = (a, b) if lead > 0 else (b, a)
    return f"The readings put {leader} ahead by {abs(lead)} ms, but {other} may have won."


def _summary(report: AuditReport, gap: Interval, query: Query) -> list[str]:
    lines = []
    if report.recorded_lead is not None:
        lines.append(_lead(query, report.recorded_lead))
    lines.append(f"Gap              {_gap(gap)}  (T({query.second}) - T({query.first}))")
    lines.append("Possible         " + ", ".join(_outcome(query, result) for result in report.possible))
    return lines


def _reading_error(scenario: Scenario, observation: Observation) -> int:
    time = scenario.times[observation.event]
    return time - observation.reading - scenario.corrections[observation.clock]


def _scenarios(
    certificate: ProvenCertificate, labels: _Labels, possible: tuple[Outcome, ...], race: Race
) -> Iterator[str]:
    low, high = certificate.scenarios.lower, certificate.scenarios.upper
    query = labels.shown_query()
    # The report orders outcomes from A to B, i.e. from the largest to the smallest gap.
    left, right = _outcome(query, possible[-1]), _outcome(query, possible[0])
    left_width, right_width = max(15, len(left)), max(15, len(right))
    label_width = min(24, WIDTH - left_width - right_width - 3)

    def row(label: str, a: int | str, b: int | str) -> str:
        values = f"{a:>{left_width}} | {b:>{right_width}}"
        if len(label) >= label_width:
            return f"{label}\n{' ' * label_width}{values}"
        return f"{label:<{label_width}}{values}"

    yield "Both scenarios satisfy every measurement."
    yield row("", left, right)
    yield "Clock corrections (ms)"
    for clock, correction in low.corrections.items():
        yield row(f"  C({clock})", correction, high.corrections[clock])
    yield "Reading errors (ms)"
    for observation in race.observations:
        if observation.event in (race.query.first, race.query.second):
            label = f"  {observation.id} (reading {observation.reading})"
            yield row(label, _reading_error(low, observation), _reading_error(high, observation))
    yield "True times (ms)"
    for event, time in low.times.items():
        yield row(f"  T({labels.event(event)})", time, high.times[event])
    yield row("Gap (ms)", certificate.gap.lo, certificate.gap.hi)


def _node(node: Node, labels: _Labels) -> str:
    if node.kind is NodeKind.ZERO:
        return "ZERO"
    symbol = "C" if node.kind is NodeKind.CORRECTION else "T"
    return f"{symbol}({labels.name(_node_key(node))})"


def _step(number: int, step: Step, labels: _Labels) -> str:
    name = labels.name((step.kind, step.id))
    return f"{number}. {step.kind.value} {name} {step.side.value}"


def _chain_line(number: int, edge: Edge, labels: _Labels) -> str:
    difference = f"{_node(edge.end, labels)} - {_node(edge.start, labels)}"
    return f"  {_step(number, edge.step, labels):<{STEP_WIDTH}} {difference} <= {edge.weight}"


def _proof(certificate: ProvenCertificate, race: Race, labels: _Labels) -> Iterator[str]:
    table = {edge.step: edge for edge in edges_of(race)}
    chains: list[tuple[str, tuple[Step, ...], str]] = []
    if certificate.verdict in (Verdict.A_PROVEN, Verdict.TIE_PROVEN):
        chains.append(("Lower", certificate.chains.lower, f"gap >= {certificate.gap.lo}"))
    if certificate.verdict in (Verdict.B_PROVEN, Verdict.TIE_PROVEN):
        chains.append(("Upper", certificate.chains.upper, f"gap <= {certificate.gap.hi}"))
    # The last step of either chain can change the name needed in the very first step.
    for _, steps, _ in chains:
        for number, step in enumerate(steps, 1):
            edge = table[step]
            if len(_chain_line(number, edge, labels)) > WIDTH:
                labels.shorten(edge, 8)
    for side, steps, bound in chains:
        yield f"{side} bound (ms)"
        yield from _chain([table[step] for step in steps], bound, labels)


def _chain(edges: list[Edge], bound: str, labels: _Labels) -> Iterator[str]:
    for number, edge in enumerate(edges, 1):
        yield _chain_line(number, edge, labels)
    difference = f"{_node(edges[-1].end, labels)} - {_node(edges[0].start, labels)}"
    total = sum(edge.weight for edge in edges)
    conclusion = f"{difference} <= {total}  ({bound})"
    aligned = f"  {'Sum':<{STEP_WIDTH}} {conclusion}"
    yield aligned if len(aligned) <= WIDTH else f"  Sum  {conclusion}"


def _conflict(certificate: ConflictCertificate, race: Race, labels: _Labels) -> Iterator[str]:
    table = {edge.step: edge for edge in edges_of(race)}
    edges = [table[step] for step in certificate.conflict]
    yield "C is a clock correction and T is a true time, both in ms."
    indent = STEP_WIDTH + 3
    for number, edge in enumerate(edges, 1):
        step = _step(number, edge.step, labels)
        if len(step) > STEP_WIDTH or indent + len(_conflict_row(edge, labels)) > WIDTH:
            # Five characters leave room for both nodes and a signed limit on an observation step.
            labels.shorten(edge, 5)
    rows = [_conflict_row(edge, labels) for edge in edges]
    weights = [f"(weight {edge.weight})" for edge in edges]
    width = max(map(len, rows))
    stacked = indent + width + 2 + max(map(len, weights)) > WIDTH
    for number, (edge, row, weight) in enumerate(zip(edges, rows, weights), 1):
        prefix = f"  {_step(number, edge.step, labels):<{STEP_WIDTH}} "
        if stacked:
            yield prefix + row
            yield " " * indent + weight
        else:
            yield f"{prefix}{row:<{width}}  {weight}"
    total = sum(edge.weight for edge in edges)
    yield f"  {'Sum':<{STEP_WIDTH}} 0 <= {total} ms, which is impossible."


def _conflict_row(edge: Edge, labels: _Labels) -> str:
    if edge.step.side is Side.LOWER:
        y, x, limit = edge.start, edge.end, f"at least {-edge.weight}"
    else:
        y, x, limit = edge.end, edge.start, f"at most {edge.weight}"
    quantity = _node(y, labels)
    if x.kind is not NodeKind.ZERO:
        quantity += f" - {_node(x, labels)}"
    return f"{quantity} is {limit}"


def _claim(query: Query, verdict: Verdict) -> str:
    a, b = query.first, query.second
    return {
        Verdict.A_PROVEN: f"{a} won",
        Verdict.B_PROVEN: f"{b} won",
        Verdict.TIE_PROVEN: f"{a} and {b} tied",
        Verdict.A_OR_TIE: f"{a} won or tied",
        Verdict.B_OR_TIE: f"{b} won or tied",
        Verdict.UNDECIDED: f"{a} or {b} may have won",
        Verdict.INCONSISTENT: "The measurements contradict each other",
    }[verdict]


def verify(report: VerifyReport) -> str:
    claim = _claim(report.query, report.verdict)
    if report.rejection is not None:
        reason = report.rejection.reason.value
        if report.verdict is Verdict.INCONSISTENT:
            claim = claim.lower()
        lines = [f"REJECTED  The certificate does not prove that {claim} ({reason})."]
        lines.append(fill(report.rejection.detail, width=70, break_on_hyphens=False))
    else:
        lines = [f"VERIFIED  {claim}, and the certificate proves it ({report.verdict.value})."]
        if report.verdict is Verdict.INCONSISTENT:
            lines.append("Checked the query and the closed conflict with negative total weight.")
        else:
            lines.append("Checked the query, both chains, the scenarios and the verdict.")
    return _with_assumption(report.assumption, lines)


def _answer(report: ThresholdReport, sync: str) -> str:
    winner = report.winner
    if report.result is ThresholdResult.ALWAYS:
        return f"ALWAYS  {winner} wins even without sync {sync}."
    if report.result is ThresholdResult.NEVER:
        return f"NEVER  No consistent limit for sync {sync} proves a winner."
    if report.result is ThresholdResult.INCONSISTENT:
        return f"INCONSISTENT  The measurements conflict even without sync {sync}."
    if report.smallest_consistent_k:
        limits = f"{report.smallest_consistent_k} <= k <= {report.k} ms"
        return f"AT_MOST  {winner} wins for {limits} on sync {sync}."
    return f"AT_MOST  {winner} wins whenever sync {sync} holds within {report.k} ms."


def threshold(report: ThresholdReport) -> str:
    certificate = report.certificate
    lines = [_answer(report, report.sync)]
    if _wrapped(lines[0]).count("\n") > 1:
        lines = [_answer(report, "#S"), f"  #S = {report.sync}"]
    claim = _claim(certificate.query, certificate.verdict)
    evidence = f"At k = {report.certificate_k} ms   {claim} ({certificate.verdict.value})"
    if isinstance(certificate, ProvenCertificate):
        evidence += f", gap {_gap(certificate.gap)}"
    lines.append(evidence)
    counter = report.counterexample
    if counter is not None:
        outcome = _outcome(certificate.query, counter.outcome)
        possibility = "A tie is possible" if counter.outcome is Outcome.TIE else f"{outcome} in one scenario"
        lines.append(f"At k = {counter.k} ms   {possibility} (gap {counter.gap} ms)")
    if report.smallest_consistent_k:
        lines.append(f"Below k = {report.smallest_consistent_k} ms the measurements conflict.")
    return _text(lines)
