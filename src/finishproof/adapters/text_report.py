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
from finishproof.domain.model import Interval, Query, Race, Side, Step, Verdict
from finishproof.domain.threshold import ThresholdResult
from finishproof.domain.verdict import Outcome

WIDTH = 80


def _text(lines: Iterable[str]) -> str:
    return "\n".join(
        line if len(line) <= WIDTH else fill(line, WIDTH, subsequent_indent="    ", break_on_hyphens=False)
        for paragraph in lines
        for line in paragraph.split("\n")
    )


def _assumption(assumption: Assumption | None) -> list[str]:
    if assumption is None:
        return []
    sync, k = assumption.sync, assumption.k
    sentence = f"Assume sync {sync} holds within {k} ms."
    if len(sentence) <= WIDTH:
        return [sentence]
    compact = f"Assume {sync} +/-{k} ms"
    if len(compact) <= WIDTH:
        return [compact]
    return [f"Assume sync #S holds within {k} ms.", f"  #S = {sync}"]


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
    lines = _assumption(report.assumption)
    if isinstance(certificate, ConflictCertificate):
        lines.extend(_conflict(certificate, assumed(race, report.assumption)))
    else:
        query = certificate.query
        summary = _summary(report, certificate.gap, query)
        # Keep both names or give a key. Truncating two similar names could hide which racer won.
        if any(len(line) > WIDTH for line in summary):
            query = Query("A", "B")
            summary = _summary(report, certificate.gap, query)
            summary.extend([f"A = {certificate.query.first}", f"B = {certificate.query.second}"])
        lines.extend(summary)
        lines.append("")
        if len(report.possible) > 1:
            lines.extend(_scenarios(certificate, query, report.possible))
        else:
            lines.extend(_proof(certificate, assumed(race, report.assumption)))
    return _text([*lines, "", report.verdict.value])


def _summary(report: AuditReport, gap: Interval, query: Query) -> list[str]:
    lines = []
    if report.recorded_lead is not None:
        lines.append(_lead(query, report.recorded_lead))
    lines.append(f"Gap              {_gap(gap)}  (T({query.second}) - T({query.first}))")
    lines.append("Possible         " + ", ".join(_outcome(query, result) for result in report.possible))
    return lines


def _scenarios(
    certificate: ProvenCertificate, query: Query, possible: tuple[Outcome, ...]
) -> Iterator[str]:
    low, high = certificate.scenarios.lower, certificate.scenarios.upper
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
    yield "True times (ms)"
    for event, time in low.times.items():
        yield row(f"  T({event})", time, high.times[event])
    yield row("Gap (ms)", certificate.gap.lo, certificate.gap.hi)


def _node(node: Node, labels: dict[str, str] | None = None) -> str:
    if node.kind is NodeKind.ZERO:
        return "ZERO"
    symbol = "C" if node.kind is NodeKind.CORRECTION else "T"
    name = labels.get(node.name, node.name) if labels else node.name
    return f"{symbol}({name})"


def _step(number: int, step: Step, labels: dict[str, str] | None = None) -> str:
    name = labels.get(step.id, step.id) if labels else step.id
    return f"{number}. {step.kind.value} {name} {step.side.value}"


def _proof(certificate: ProvenCertificate, race: Race) -> Iterator[str]:
    table = {edge.step: edge for edge in edges_of(race)}
    labels: dict[str, str] = {}
    if certificate.verdict in (Verdict.A_PROVEN, Verdict.TIE_PROVEN):
        yield "Lower bound (ms)"
        yield from _chain(table, certificate.chains.lower, f"gap >= {certificate.gap.lo}", labels)
    if certificate.verdict in (Verdict.B_PROVEN, Verdict.TIE_PROVEN):
        yield "Upper bound (ms)"
        yield from _chain(table, certificate.chains.upper, f"gap <= {certificate.gap.hi}", labels)
    for name, label in labels.items():
        yield f"  {label} = {name}"


def _chain(
    table: dict[Step, Edge], steps: tuple[Step, ...], bound: str, labels: dict[str, str]
) -> Iterator[str]:
    edges = [table[step] for step in steps]

    def line(number: int, edge: Edge) -> str:
        difference = f"{_node(edge.end, labels)} - {_node(edge.start, labels)}"
        return f"  {_step(number, edge.step, labels):<27} {difference} <= {edge.weight}"

    for number, edge in enumerate(edges, 1):
        if len(line(number, edge)) > WIDTH:
            # Eight-character names leave room for a full signed weight. '#' cannot start a real ID.
            for name in (edge.step.id, edge.start.name, edge.end.name):
                if len(name) > 8:
                    labels.setdefault(name, f"#{len(labels) + 1}")
        yield line(number, edge)
    difference = f"{_node(edges[-1].end, labels)} - {_node(edges[0].start, labels)}"
    total = sum(edge.weight for edge in edges)
    conclusion = f"{difference} <= {total}  ({bound})"
    yield f"  {'Sum':<27} {conclusion}" if len(conclusion) <= WIDTH - 30 else f"  Sum  {conclusion}"


def _conflict(certificate: ConflictCertificate, race: Race) -> Iterator[str]:
    table = {edge.step: edge for edge in edges_of(race)}
    yield "These measurements cannot all hold (ms)."
    yield "C is a clock correction and T is a true time."
    for number, step in enumerate(certificate.conflict, 1):
        edge = table[step]
        if step.side is Side.LOWER:
            y, x, limit = edge.start, edge.end, f"at least {-edge.weight}"
        else:
            y, x, limit = edge.end, edge.start, f"at most {edge.weight}"
        quantity = _node(y) if x.kind is NodeKind.ZERO else f"{_node(y)} - {_node(x)}"
        yield f"  {_step(number, step)}   {quantity} is {limit}  (weight {edge.weight})"
    total = sum(table[step].weight for step in certificate.conflict)
    yield f"  Sum   0 <= {total} ms, which is impossible."


def verify(report: VerifyReport) -> str:
    lines = _assumption(report.assumption)
    if report.rejection is not None:
        lines.append(f"REJECTED  {report.rejection.reason.value}")
        lines.append(fill(report.rejection.detail, width=70, break_on_hyphens=False))
    else:
        lines.append(f"VERIFIED  {report.verdict.value}")
        if report.verdict is Verdict.INCONSISTENT:
            lines.append("Checked the query and the closed conflict with negative total weight.")
        else:
            lines.append("Checked the query, both chains, the scenarios and the verdict.")
    return _text(lines)


def _answer(report: ThresholdReport) -> str:
    sync, winner = report.sync, report.winner
    if report.result is ThresholdResult.ALWAYS:
        return f"ALWAYS  {winner} wins even without sync {sync}."
    if report.result is ThresholdResult.NEVER:
        return f"NEVER  No consistent limit for sync {sync} proves a winner."
    if report.result is ThresholdResult.INCONSISTENT:
        return f"INCONSISTENT  The measurements conflict even without sync {sync}."
    if report.smallest_consistent_k:
        limits = f"{report.smallest_consistent_k} <= k <= {report.k} ms"
        return f"AT_MOST  Sync {sync} proves a win for {winner} when {limits}."
    return f"AT_MOST  {winner} is certain to win if sync {sync} holds within {report.k} ms."


def threshold(report: ThresholdReport) -> str:
    certificate = report.certificate
    lines = [_answer(report)]
    evidence = f"At k = {report.certificate_k} ms   {certificate.verdict.value}"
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
