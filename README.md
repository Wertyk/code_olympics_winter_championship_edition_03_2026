# FinishProof

**Discipline: Precision**

The clocks put A ahead by 5 ms, yet B could have won by 1 ms.
FinishProof shows which finishes fit every measurement and gives evidence you can check.

```console
$ PYTHONPATH=src python3 -m finishproof audit examples/photo_finish.json --proof proof.json
UNDECIDED  The readings put A ahead by 5 ms, but B may have won.
Recorded lead    A by 5 ms
Gap              [-1, 11] ms  (T(B) - T(A))
Possible         A wins, tie, B wins

Both scenarios satisfy every measurement.
                                 B wins |          A wins
Clock corrections (ms)
  C(left)                             2 |              -2
  C(right)                           -2 |               2
Reading errors (ms)
  o1 (reading 10000)                  1 |              -1
  o2 (reading 10005)                 -1 |               1
True times (ms)
  T(A)                            10003 |            9997
  T(B)                            10002 |           10008
Gap (ms)                             -1 |              11
```

## Run and test

Use Python 3.11 or newer in the project root. The shell commands run from source.
The audit above writes or replaces `proof.json`. Check it against the original race.

```console
$ PYTHONPATH=src python3 -m finishproof verify examples/photo_finish.json proof.json
VERIFIED  The certificate proves the verdict UNDECIDED.
Checked the query, both chains, the scenarios and the verdict.
```

Run `python3 run_tests.py`. Allow about half a minute, plus the first download of test dependencies.

For a shorter command, or on Windows, run `python -m pip install .` in a virtual environment. Then type
`finishproof` in place of `PYTHONPATH=src python3 -m finishproof`.

## Try to break it

**1. Tighten the sync from 4 ms to 2 ms.** The same readings now prove a win.

```console
$ PYTHONPATH=src python3 -m finishproof audit examples/photo_finish.json --assume s1=2
Assume sync s1 holds within 2 ms.
A_PROVEN  A won: every scenario that fits the measurements says so.
Recorded lead    A by 5 ms
Gap              [1, 9] ms  (T(B) - T(A))
Possible         A wins

Lower bound (ms)
  1. observation o2 lower     C(right) - T(B) <= -10004
  2. sync s1 lower            C(left) - C(right) <= 2
  3. observation o1 upper     T(A) - C(left) <= 10001
  Sum                         T(A) - T(B) <= -1  (gap >= 1)
```

**2. Find the loosest sync that still proves A won.**

```console
$ PYTHONPATH=src python3 -m finishproof threshold examples/photo_finish.json --sync s1
AT_MOST  A is certain to win if sync s1 holds within 2 ms.
At k = 2 ms   A_PROVEN, gap [1, 9] ms
At k = 3 ms   A tie is possible (gap 0 ms)
```

**3. Change one digit.** The supplied forgery raises the lower bound from 1 to 2.

```console
$ PYTHONPATH=src python3 -m finishproof verify examples/calibrated.json examples/tampered_proof.json
REJECTED  The certificate does not prove A_PROVEN (R_CHAIN_WEIGHT).
The lower chain adds up to -1, but the claimed lower bound 2 needs a
weight of -2.
```

**4. Demand a difference of at least 10 ms between corrections bounded by ±2 ms.**

```console
$ PYTHONPATH=src python3 -m finishproof audit examples/contradiction.json
INCONSISTENT  No scenario fits all measurements: they contradict each other.
C is a clock correction and T is a true time, both in ms.
  1. clock right upper        C(right) is at most 2              (weight 2)
  2. sync s1 lower            C(right) - C(left) is at least 10  (weight -10)
  3. clock left lower         C(left) is at least -2             (weight 2)
  Sum                         0 <= -6 ms, which is impossible.
```

**5. Give a bad limit and a missing race.** The argument error comes first.

```console
$ PYTHONPATH=src python3 -m finishproof verify missing.json proof.json --assume s1=x
finishproof: --assume expects ID=K with K from 0 to 2000000000000
```

## What the proof covers

For the two queried events, a consistent race gives the exact gap range and all possible outcomes.
A contradiction gives a set of measurements that cannot hold together. The proof covers the stated
bounds only. It cannot authenticate readings or judge their honesty.

The [model](SPEC.md) uses constant clock corrections and closed, bounded intervals in whole milliseconds.
It excludes drift, probabilities, separate starts and rankings of more than two events.
See [edge cases](EDGE_CASES.md) for limits and failures.

## How it works

Each interval gives two inequalities. Adding a chain of them bounds the gap. A scenario that reaches
the bound proves it is tight. The audit checks its own certificate before printing the verdict.
The [design](DESIGN.md) works through the sums.

```text
race ──→ solver ──→ certificate ──→ verifier ──→ verdict
  └───────────────────────────────────↑
```

## Decisions

- Integer arithmetic keeps a tie distinct from a win by one millisecond.
- Difference constraints let all readings share one correction per clock.
- A separate verifier reconstructs each step so a solver mistake can be caught.
- Strict JSON rejects duplicate keys before a reader can silently discard a measurement.
- The standard library suffices, so running a race needs no package installation.

## How the tests earn trust

Pytest collects **1,430 tests**, including **76 edge cases** and **13 guards** that inject faults.
A brute-force oracle checks at least **2,000 distinct audit races** and **1,000 distinct threshold cases**.
See [the tests behind each claim](TESTING.md).

## How AI was used

A person chose the problem, set the process rules and takes responsibility for the result.
Claude (Claude Code) wrote the specification before the code, split the work, reviewed every change
and ran the tests.

AI coding agents wrote the code and tests. Claude Opus 5.5, accessed through a third-party endpoint,
wrote the skeleton, oracle, model, solver, audit, certificates, verifier and threshold.
When its quota ran out, OpenAI Codex (gpt-6.3-astra) wrote the rest. Claude Code itself fixed one
failure that only Windows showed.

Expected results came from the specification, hand calculations and a brute-force oracle written
before the solver by a separate session that had never seen it. DeepSeek suggested hostile inputs
and supplied no expected results.

OpenAI Codex (gpt-6.3-astra) reviewed each finished milestone once. Each review used a fresh session
that had written none of the code.

Video: to be added
