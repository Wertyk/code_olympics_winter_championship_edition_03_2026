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
from finishproof.domain.model import Interval, Observation, Query, Race, Scenario, Side, Step, Verdict
from finishproof.domain.threshold import ThresholdResult
from finishproof.domain.verdict import Outcome

WIDTH = 80
STEP_WIDTH = 27


def _text(lines: Iterable[str]) -> str:
    return "\n".join(
        line if len(line) <= WIDTH else fill(line, WIDTH, subsequent_indent="    ", break_on_hyphens=False)
        for paragraph in lines
        for line in paragraph.split("\n")
    )


def _with_assumption(assumption: Assumption | None, lines: list[str]) -> str:
    if assumption is None:
        return _text(lines)
    sync, k = assumption.sync, assumption.k
    sentence = f"Assume sync {sync} holds within {k} ms."
    if len(sentence) <= WIDTH:
        return _text([sentence, *lines])
    compact = f"Assume {sync} +/-{k} ms"
    if len(compact) <= WIDTH:
        return _text([compact, *lines])
    return _text([f"Assume sync #S holds within {k} ms.", lines[0], f"  #S = {sync}", *lines[1:]])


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
    if isinstance(certificate, ConflictCertificate):
        lines = [f"{report.verdict.value}  No scenario fits all measurements: they contradict each other."]
        lines.extend(_conflict(certificate, assumed(race, report.assumption)))
    else:
        query = certificate.query
        lines = _summary(report, certificate.gap, query)
        # Keep both names or give a key. Truncating two similar names could hide which racer won.
        if any(len(line) > WIDTH for line in lines):
            query = Query("A", "B")
            lines = _summary(report, certificate.gap, query)
            lines.extend([f"A = {certificate.query.first}", f"B = {certificate.query.second}"])
        lines.append("")
        if len(report.possible) > 1:
            lines.extend(_scenarios(certificate, query, report.possible, race))
        else:
            lines.extend(_proof(certificate, assumed(race, report.assumption)))
    return _with_assumption(report.assumption, lines)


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
    lines = [f"{report.verdict.value}  {_explanation(report, query)}"]
    if report.recorded_lead is not None:
        lines.append(_lead(query, report.recorded_lead))
    lines.append(f"Gap              {_gap(gap)}  (T({query.second}) - T({query.first}))")
    lines.append("Possible         " + ", ".join(_outcome(query, result) for result in report.possible))
    return lines


def _reading_error(scenario: Scenario, observation: Observation) -> int:
    time = scenario.times[observation.event]
    return time - observation.reading - scenario.corrections[observation.clock]


def _scenarios(
    certificate: ProvenCertificate, query: Query, possible: tuple[Outcome, ...], race: Race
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
    yield "Reading errors (ms)"
    for observation in race.observations:
        if observation.event in (race.query.first, race.query.second):
            label = f"  {observation.id} (reading {observation.reading})"
            yield row(label, _reading_error(low, observation), _reading_error(high, observation))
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


def _shorten(edge: Edge, labels: dict[str, str], limit: int) -> None:
    # '#' cannot start a real identifier.
    for name in (edge.step.id, edge.start.name, edge.end.name):
        if len(name) > limit:
            labels.setdefault(name, f"#{len(labels) + 1}")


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
        return f"  {_step(number, edge.step, labels):<{STEP_WIDTH}} {difference} <= {edge.weight}"

    for number, edge in enumerate(edges, 1):
        if len(line(number, edge)) > WIDTH:
            _shorten(edge, labels, 8)
        yield line(number, edge)
    difference = f"{_node(edges[-1].end, labels)} - {_node(edges[0].start, labels)}"
    total = sum(edge.weight for edge in edges)
    conclusion = f"{difference} <= {total}  ({bound})"
    aligned = f"  {'Sum':<{STEP_WIDTH}} {conclusion}"
    yield aligned if len(aligned) <= WIDTH else f"  Sum  {conclusion}"


def _conflict(certificate: ConflictCertificate, race: Race) -> Iterator[str]:
    table = {edge.step: edge for edge in edges_of(race)}
    edges = [table[step] for step in certificate.conflict]
    yield "C is a clock correction and T is a true time, both in ms."
    labels: dict[str, str] = {}
    indent = STEP_WIDTH + 3
    for number, edge in enumerate(edges, 1):
        step = _step(number, edge.step, labels)
        if len(step) > STEP_WIDTH or indent + len(_conflict_row(edge, labels)) > WIDTH:
            # Five characters leave room for both nodes and a signed limit on an observation step.
            _shorten(edge, labels, 5)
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
    for name, label in labels.items():
        yield f"  {label} = {name}"


def _conflict_row(edge: Edge, labels: dict[str, str]) -> str:
    if edge.step.side is Side.LOWER:
        y, x, limit = edge.start, edge.end, f"at least {-edge.weight}"
    else:
        y, x, limit = edge.end, edge.start, f"at most {edge.weight}"
    quantity = _node(y, labels)
    if x.kind is not NodeKind.ZERO:
        quantity += f" - {_node(x, labels)}"
    return f"{quantity} is {limit}"


def verify(report: VerifyReport) -> str:
    if report.rejection is not None:
        reason = report.rejection.reason.value
        lines = [f"REJECTED  The certificate does not prove {report.verdict.value} ({reason})."]
        lines.append(fill(report.rejection.detail, width=70, break_on_hyphens=False))
    else:
        lines = [f"VERIFIED  The certificate proves the verdict {report.verdict.value}."]
        if report.verdict is Verdict.INCONSISTENT:
            lines.append("Checked the query and the closed conflict with negative total weight.")
        else:
            lines.append("Checked the query, both chains, the scenarios and the verdict.")
    return _with_assumption(report.assumption, lines)


def _answer(report: ThresholdReport, sync: str, winner: str | None) -> str:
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
    lines = [_answer(report, report.sync, report.winner)]
    if len(lines[0]) > WIDTH:
        lines = [_answer(report, "#S", report.winner), f"  #S = {report.sync}"]
        if len(lines[0]) > WIDTH and report.winner is not None:
            winner = "A" if report.winner == certificate.query.first else "B"
            lines[0] = _answer(report, "#S", winner)
            lines.append(f"  {winner} = {report.winner}")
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
