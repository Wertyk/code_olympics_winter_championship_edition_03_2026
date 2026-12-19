# FinishProof specification

Version 1. This document was written before the code. Tests take their expected answers from here,
never from what the program prints.

## 1. The question

Two racers were timed by imperfect clocks. Does it follow from the measurements that one of them won?

FinishProof answers with exactly one verdict and evidence for it:

- if only one outcome is possible, be it a win or a tie, a proof built from the original measurements;
- if several are possible, concrete scenarios that satisfy every measurement and end differently;
- if the measurements contradict each other, the measurements that cannot all be true.

## 2. Model

All quantities are integers in milliseconds.

| Quantity | Meaning |
|---|---|
| `C(c)` | Correction of clock `c`: one unknown constant, added to **every** reading of that clock |
| `T(e)` | True time of event `e` on the common time scale |

Three kinds of measurement restrict them. All of them hold at the same time.

| Kind | Fields | Meaning |
|---|---|---|
| clock | `correction: [lo, hi]` | `lo <= C(clock) <= hi` |
| observation | `event, clock, reading, error` | `reading - error <= T(event) - C(clock) <= reading + error` |
| sync | `from, to, range: [lo, hi]` | `lo <= C(to) - C(from) <= hi` |

In words: true time = reading + clock correction + an error of at most `error` in either direction.
All intervals are closed. Each observation has its own error; observations by one clock share its correction.

The query `[A, B]` names two events. The **gap** is

    gap = T(B) - T(A)

A positive gap means A finished first. A negative gap means B finished first. Zero is a tie.

A **scenario** is a choice of every `C` and every `T` that satisfies all measurements.
`lower` and `upper` are the smallest and the largest gap over all scenarios. Both are reached by some scenario,
and so is every integer between them.

## 3. Race file

A race file is one JSON object. Every field shown is required and no other field is allowed.

```json
{
  "version": 1,
  "unit": "ms",
  "clocks": [
    {"id": "left", "correction": [-2, 2]},
    {"id": "right", "correction": [-2, 2]}
  ],
  "observations": [
    {"id": "o1", "event": "A", "clock": "left", "reading": 10000, "error": 1},
    {"id": "o2", "event": "B", "clock": "right", "reading": 10005, "error": 1}
  ],
  "sync": [
    {"id": "s1", "from": "left", "to": "right", "range": [-4, 4]}
  ],
  "query": ["A", "B"]
}
```

Rules:

- `version` is the integer `1`; `unit` is the string `"ms"`.
- `sync` may be an empty list. A clock may have no observations.
- An identifier has 1 to 64 characters: ASCII letters, digits, `_`, `-`, `.`; the first is a letter or a digit.
- Identifiers are case-sensitive and unique within their list. An event is defined by the observations that name it.
- An event may have several observations. They all hold at once; none is preferred.
- Events outside the query are allowed. They still restrict the clocks (see example 6.4).
- A sync connects two different clocks. The query names two different events, each with at least one observation.
- `lo <= hi` in every interval, and `error >= 0`.

### 3.1 Limits

| What | Limit |
|---|---|
| Race file | 65 536 bytes |
| Certificate file | 262 144 bytes |
| JSON nesting | 8 levels |
| Clocks plus distinct events | 64 |
| Clocks plus observations plus syncs | 256 |
| Absolute value of a number in a race file | 1 000 000 000 000 |
| Absolute value of a number in a certificate | 10 000 000 000 000 |

The outermost object is level 1, and every object or list inside another adds one. A race has 4 levels.
A value exactly at a limit is accepted. One past it is rejected. No more than one byte beyond the file limit is read.

Time budget at these limits: 2 seconds for `audit` and for `verify`, 10 seconds for `threshold`.

### 3.2 Strict JSON

The file is UTF-8 without a byte order mark. These are errors, although many JSON parsers accept them silently:

- a key that appears twice in one object;
- `NaN`, `Infinity`, `-Infinity`;
- a fraction or an exponent, even when the value is whole (`1.0`, `1e3`);
- `true` or `false` in place of a number, a number in a string, `null` in place of a value;
- anything after the closing brace except whitespace.

### 3.3 Input errors

Checks run in four stages. A stage starts only if the previous one found nothing, and the first error ends the run.

| Stage | Code | Cause |
|---|---|---|
| 1. File | `E_IO` | The file cannot be read or written |
| | `E_TOO_LARGE` | The file exceeds its size limit |
| | `E_ENCODING` | Invalid UTF-8, or a byte order mark |
| | `E_EMPTY` | Nothing but whitespace |
| | `E_DEPTH` | Nesting exceeds the limit |
| | `E_JSON` | Not valid JSON |
| 2. Keys | `E_DUPLICATE_KEY` | A key appears twice in one object, at any level |
| 3. Values | `E_FIELD` | A field is missing or unknown |
| | `E_TYPE` | Wrong JSON type, wrong length of a list, or a word outside its fixed set |
| | `E_NUMBER` | A number is not a plain integer |
| | `E_RANGE` | A number exceeds the limit |
| | `E_VERSION` | Unsupported `version` |
| | `E_UNIT` | Unsupported `unit` |
| | `E_ID` | Malformed identifier |
| 4. Race | `E_DUPLICATE_ID` | An identifier appears twice in its list |
| | `E_LIMIT` | Too many clocks, events or measurements |
| | `E_INTERVAL` | `lo > hi`, or a negative `error` |
| | `E_REFERENCE` | Unknown clock, event or sync |
| | `E_SYNC` | A sync connects a clock to itself |
| | `E_QUERY` | The query names the same event twice |

Stage 1 checks in the order shown. Stage 3 looks at `version` before anything else, so a file of a future version is
reported as `E_VERSION`. If one stage has several errors, the same file always gives the same one.
A `unit` that is not a string is `E_TYPE`, and any other string than `"ms"` is `E_UNIT`; `version` likewise.

A certificate file goes through stages 1 to 3. A malformed argument is
reported before any file is opened. That includes a sync identifier that section 3 does not allow; an allowed one that the
race does not have is `E_REFERENCE`. `verify` then checks the race file completely, and whether it has the sync of
`--assume`, before it opens the certificate.

A message has the form `error[CODE] LOCATION: explanation`. The location is a line and a column for `E_DEPTH` and
`E_JSON` (LF, CR and CRLF each end a line), the file name for the other codes of stage 1, and a JSON path such as `$.clocks[0].id` from stage 2 on.
For an unknown sync on the command line it is the option, `--sync` or `--assume`. Text taken from the input is escaped to ASCII and
cut to 40 characters; of a file name the end is kept, since that is the part that tells files apart.

## 4. Verdicts

| Verdict | Condition | Possible outcomes |
|---|---|---|
| `A_PROVEN` | `lower > 0` | A |
| `B_PROVEN` | `upper < 0` | B |
| `TIE_PROVEN` | `lower = upper = 0` | tie |
| `A_OR_TIE` | `lower = 0 < upper` | A, tie |
| `B_OR_TIE` | `lower < 0 = upper` | B, tie |
| `UNDECIDED` | `lower < 0 < upper` | A, B, tie |
| `INCONSISTENT` | No scenario exists | none |

In verdict names A is the first event of the query and B is the second, whatever the events are called.

A gap of `+1` or `-1` is a win; `0` is a tie. So `lower = 1` proves A and `lower = 0` does not.

`UNDECIDED` is a correct answer, not an error.

The **recorded lead** is the reading of B minus the reading of A. It is reported only when each of the two events
has exactly one observation, and it never affects the verdict.

## 5. Certificate

A certificate lets anyone check the verdict without trusting, or even running, the solver.

### 5.1 Steps

Each measurement `lo <= y - x <= hi` gives two inequalities. A step names one of them:

| `side` | Inequality | Goes from | Goes to | Weight |
|---|---|---|---|---|
| `"upper"` | `y - x <= hi` | `x` | `y` | `hi` |
| `"lower"` | `x - y <= -lo` | `y` | `x` | `-lo` |

| `kind` | `x` | `y` | `lo` | `hi` |
|---|---|---|---|---|
| `"clock"` | `ZERO` | `C(clock)` | `lo` | `hi` |
| `"observation"` | `C(clock)` | `T(event)` | `reading - error` | `reading + error` |
| `"sync"` | `C(from)` | `C(to)` | `lo` | `hi` |

`ZERO` is the constant 0. A step is written `{"kind": "sync", "id": "s1", "side": "upper"}`.

When each step starts where the previous one ended, adding the inequalities cancels everything in between.
A path from `x` to `y` with total weight `w` therefore proves `y - x <= w`.

### 5.2 Certificate of a consistent race

```json
{
  "version": 1,
  "query": ["A", "B"],
  "verdict": "A_PROVEN",
  "gap": [1, 9],
  "chains": {"lower": [], "upper": []},
  "scenarios": {
    "lower": {"corrections": {"left": 2, "right": 0}, "times": {"A": 10003, "B": 10004}},
    "upper": {"corrections": {"left": -2, "right": 0}, "times": {"A": 9997, "B": 10006}},
    "tie": null
  }
}
```

(The chains are shown empty for brevity. Section 6.1 writes them out; a real certificate never has an empty chain.)

- `chains.upper` is a path from `T(A)` to `T(B)` with weight `upper`. It proves `gap <= upper`.
- `chains.lower` is a path from `T(B)` to `T(A)` with weight `-lower`. It proves `gap >= lower`.
- `scenarios.lower` and `scenarios.upper` reach the two bounds, so the bounds cannot be tightened.
- `scenarios.tie` has gap 0. It is present when `lower <= 0 <= upper` and `null` otherwise.

Every scenario lists every clock and every event of the race, and nothing else.

### 5.3 Certificate of an inconsistent race

```json
{"version": 1, "query": ["A", "B"], "verdict": "INCONSISTENT", "conflict": []}
```

`conflict` is a closed path with a negative weight: every step starts where the previous one ended, and the last one
returns to the start of the first. It proves `0 <= w` for a negative `w`, which is impossible.
(Again shown empty for brevity; see 6.5.) The conflict is not promised to be the shortest one.

In both variants every field shown is required and no other is allowed, at every level; only `tie` may be `null`.
Which of the two variants applies is decided by `verdict`. What breaks this shape is an input error (`E_FIELD`, `E_TYPE`).
The keys of `corrections` and `times` are identifiers, not fields: a missing or an extra one depends on the race and is
therefore a rejection (`R_SCENARIO_SHAPE`).

### 5.4 Verification

The verifier receives the race file and the certificate. It derives the meaning of each step from the race file itself
and does not use the solver. It rejects with the first reason that applies:

| Reason | Cause |
|---|---|
| `R_QUERY` | The certificate answers a different query |
| `R_UNKNOWN_STEP` | A step names a measurement that the race does not have |
| `R_BROKEN_CHAIN` | A chain is empty, a step does not start where the previous one ended, or the chain starts or ends at the wrong place |
| `R_CHAIN_WEIGHT` | The weight of a chain is not the claimed bound |
| `R_SCENARIO_SHAPE` | A scenario lacks a clock or an event, or has an extra one |
| `R_SCENARIO_VIOLATION` | A scenario breaks a measurement |
| `R_SCENARIO_GAP` | A scenario does not have the gap it is supposed to have |
| `R_TIE` | The tie scenario is `null` although a tie is possible, or present although it is not |
| `R_VERDICT` | The verdict does not follow from the bounds |
| `R_OPEN_CYCLE` | The conflict is empty, a step does not start where the previous one ended, or the last step does not return to the start of the first |
| `R_CYCLE_WEIGHT` | The weight of the conflict is not negative |

A file that does not have the shape of a certificate is an input error (section 3.3), not a rejection.

A certificate is accepted exactly when it proves its verdict for the given race. It carries no signature:
it says nothing about who made it or whether the readings are honest.

`audit` passes its own certificate to the verifier before it prints a verdict. If the verifier rejected it,
`audit` would print no verdict, report an internal error and exit with code 1.

## 6. Worked examples

All numbers here were derived by hand and confirmed by enumerating every integer scenario.

### 6.1 Photo finish

The race of section 3, with sync range `[-k, k]`. Corrections cancel except for their difference:

    gap = 5 + (C(right) - C(left)) + (error of o2 - error of o1)

The difference of corrections lies in `[-min(k, 4), min(k, 4)]` and the difference of errors in `[-2, 2]`.

| k | gap | Verdict | Integer scenarios |
|---:|---|---|---:|
| 4 | [-1, 11] | `UNDECIDED` | 225 |
| 3 | [0, 10] | `A_OR_TIE` | 207 |
| 2 | [1, 9] | `A_PROVEN` | 171 |
| 1 | [2, 8] | `A_PROVEN` | 117 |
| 0 | [3, 7] | `A_PROVEN` | 45 |

The recorded lead is 5 in every row.

Lower chain for `k = 2`, proving `T(A) - T(B) <= -1`, that is `gap >= 1`:

| Step | Inequality | Weight |
|---|---|---:|
| observation o2, lower | `C(right) - T(B) <= -(10005 - 1)` | -10004 |
| sync s1, lower | `C(left) - C(right) <= -(-2)` | 2 |
| observation o1, upper | `T(A) - C(left) <= 10000 + 1` | 10001 |
| **Sum** | `T(A) - T(B) <= -1` | **-1** |

Upper chain for `k = 2`: observation o1 lower (-9999), sync s1 upper (2), observation o2 upper (10006). Sum 9.

With the query `["B", "A"]` every gap interval `[lower, upper]` becomes `[-upper, -lower]`.
For `k = 3` that is `[-10, 0]`, `B_OR_TIE`. For `k = 2` it is `[-9, -1]`, `B_PROVEN`.

### 6.2 One clock

Both events are observed by one clock with correction `[-50, 50]`: A at 10000, B at 10005, errors 1.
The correction is shared, so it cancels. The gap is `5 + [-2, 2] = [3, 7]`, `A_PROVEN`.
Treating the correction as independent for each reading would give `[-97, 107]`, which is wrong.

### 6.3 Exact tie

One clock with correction `[-5, 5]`, both readings 10000, both errors 0. The gap is `[0, 0]`, `TIE_PROVEN`.

### 6.4 A shared flash

Two clocks with corrections `[-50, 50]` and no sync. Readings of A and B as in 6.1.
Both clocks also saw one flash F with error 0: `left` at 5000 and `right` at `r`.
The flash happened once, so `C(right) - C(left) = 5000 - r`.

| r | Gap | Verdict |
|---:|---|---|
| 5003 | [0, 4] | `A_OR_TIE` |
| 5002 | [1, 5] | `A_PROVEN` |

### 6.5 Contradiction

The race of section 3, with sync range `[10, 12]`. Corrections within 2 ms of zero cannot differ by 10 ms.

| Step | Inequality | Weight |
|---|---|---:|
| clock right, upper | `C(right) - ZERO <= 2` | 2 |
| sync s1, lower | `C(left) - C(right) <= -10` | -10 |
| clock left, lower | `ZERO - C(left) <= 2` | 2 |
| **Sum** | `0 <= -6` | **-6** |

The verdict is `INCONSISTENT`.

### 6.6 Two observations of one event

One clock with correction `[-3, 3]`, all errors 1. A was read twice, at 10000 and at 10001; B once, at 10003.

| Observations of A | Gap | Verdict |
|---|---|---|
| 10000 only | [1, 5] | `A_PROVEN` |
| 10001 only | [0, 4] | `A_OR_TIE` |
| both | [1, 4] | `A_PROVEN` |

## 7. Synchronisation threshold

`threshold` answers: how closely must two clocks agree for a winner to be proven?

It takes the identifier of a sync. The range of that sync in the file is ignored and replaced by `[-k, k]`.
A larger `k` only adds scenarios, so once a winner stops being proven, no larger `k` proves one.

| Result | Meaning |
|---|---|
| `ALWAYS` | A winner is proven even without this sync |
| `AT_MOST` | A winner is proven for `k` up to the reported value and not for the next one |
| `NEVER` | No winner is proven even for the smallest `k` that does not contradict the other measurements |
| `INCONSISTENT` | The other measurements already contradict each other |

`smallest_consistent_k` is the smallest `k` for which a scenario exists. Below it the race is contradictory,
and a contradiction is not a proof of a win.

No two corrections differ by more than 2 000 000 000 000, so a race without the sync is the same as the race at
`k = 2 000 000 000 000`. That value is written `K` below. No larger `k` needs to be considered.

Each part of the answer has its own evidence:

| Result | `winner` | `k` | `smallest_consistent_k` | Certificate for the race at | Counterexample |
|---|---|---|---|---|---|
| `ALWAYS` | event | `null` | number | `K` | `null` |
| `AT_MOST` | event | number | number | `k` | at `k + 1` |
| `NEVER` | `null` | `null` | number | `smallest_consistent_k` | `null` |
| `INCONSISTENT` | `null` | `null` | `null` | `K` | `null` |

- The counterexample is a scenario at `k + 1` in which the winner does not win. Its `gap` is the gap of that scenario.
- A scenario at `smallest_consistent_k` shows that this `k` is consistent.
- When `smallest_consistent_k` is a positive number `m`, a conflict certificate for the race at `m - 1` shows that nothing
  smaller is consistent. Otherwise this certificate is `null`.

Each certificate can be checked with `verify --assume` (section 8) against the original race file.

| Race | Result |
|---|---|
| 6.1 | `AT_MOST`, A, `k = 2`, smallest consistent 0. At `k = 3` a tie is possible |
| 6.1 with the reading of B changed to 10001 | `NEVER`, smallest consistent 0, gap [-1, 3] |
| 6.2 with a second clock, unused, and a sync to it | `ALWAYS`, A |
| `C(left)` in [0, 0], `C(right)` in [-6, -3], A at 10000, B at 10007, errors 1 | `AT_MOST`, A, `k = 4`, smallest consistent 3 |

## 8. Command line

```
finishproof audit RACE [--assume ID=K] [--proof FILE] [--json]
finishproof verify RACE CERTIFICATE [--assume ID=K] [--json]
finishproof threshold RACE --sync ID [--json]
finishproof --help
finishproof --version
```

- `-` in place of one file name reads standard input. It may be used once per command.
- `--assume ID=K` treats the race as if the range of sync `ID` were `[-K, K]`, with `K` from 0 to 2 000 000 000 000.
  It answers "what if these clocks agreed within `K` ms", and the output says that it is an assumption. An unknown sync is
  `E_REFERENCE`.
- `--proof FILE` writes the certificate. An existing file is replaced, unless it is the race file itself, however
  either of the two was named (`E_IO`).
  `--proof -` is a wrong argument: `-` stands for input only.
- Output is ASCII. With `--json`, standard output holds one JSON document and nothing else.
- Errors (exit codes 1 and 2) go to standard error, and then standard output stays empty. The one exception is a failure while
  the answer is being written: what is already out cannot be taken back. So a program that reads the answer must look at the
  exit code first.
  `INCONSISTENT` and a rejected certificate are answers, so they go to standard output.
- If standard output is closed early, the program stops without a traceback. If it cannot be written for another reason,
  such as a full disk, that is `E_IO`.
- `--help` also works after a command. Without a command the same help goes to standard error, with exit code 2.
- The first line of a text answer is the result in capitals and one sentence that says it in words, with the real names of
  the events. Further down, long names may be replaced by `#A`, `#B` and similar aliases, which the report explains. After an assumption it
  is preceded by the line that names the assumption. A sentence longer than 80 characters continues on the next line. That
  a racer won is in the first line even if the name has 64 characters.
- `A` and `B` in the name of a verdict are positions in the query, so every text that shows such a name also says in words which
  racer is meant: `verify` for the claim of the certificate, `threshold` for the verdict at the `k` of its certificate.

| Exit code | Meaning |
|---:|---|
| 0 | The question was answered: any verdict except `INCONSISTENT`, or a certificate accepted |
| 1 | Internal error; never expected |
| 2 | Wrong arguments, unreadable file or invalid input |
| 3 | `audit` or `threshold` found the measurements inconsistent |
| 4 | `verify` rejected the certificate |

`verify` exits with 0 for a valid certificate of inconsistency: the certificate is right.

JSON output:

| Command | Fields |
|---|---|
| `audit` | `verdict`, `a`, `b`, `gap` (`[lower, upper]` or `null`), `possible` (from `"A"`, `"TIE"`, `"B"`, in this order), `recorded_lead` (or `null`), `assume` (`{"sync", "k"}` or `null`), `certificate` |
| `verify` | `result` (`"VERIFIED"` or `"REJECTED"`), `verdict`, `a`, `b` (the verdict and the query in the certificate), `reason`, `detail` (both `null` when verified), `assume` |
| `threshold` | `sync`, `result`, `winner`, `k`, `smallest_consistent_k`, `certificate_k` (the `k` that the certificate is about), `certificate`, `counterexample` (`{"k", "gap", "scenario"}` or `null`), `smallest_consistent_scenario` (a scenario at `smallest_consistent_k` or `null`), `conflict_below` (the certificate at `smallest_consistent_k - 1` or `null`) |

## 9. Not supported

- Clocks that drift: a correction is one constant for the whole race.
- Probabilities: every value inside an interval is possible, none is more likely.
- Units other than whole milliseconds.
- Separate start times, or a ranking of more than two events in one run.
- Open intervals, and one-sided or unbounded corrections.
- Judging whether the readings or the stated errors are honest.
