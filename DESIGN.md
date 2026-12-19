# How FinishProof proves a finish

## From two readings to a range

In [photo_finish.json](examples/photo_finish.json) the left clock read 10,000 ms for A and the
right clock read 10,005 ms for B. The query `["A", "B"]` asks about B's true time minus A's.
Positive means A finished first, negative means B finished first and zero means a tie.

Each clock has one correction, L or R, shared by all its readings. The observations have their
own signed errors a and b. A **scenario** assigns a correction to every clock and a true time
to every event such that all measurements hold.

```text
T(A) = 10000 + L + a          -2 <= L <= 2       -1 <= a <= 1
T(B) = 10005 + R + b          -2 <= R <= 2       -1 <= b <= 1
gap  = T(B) - T(A) = 5 + (R - L) + (b - a)
```

The sync `s1` says `-4 <= R - L <= 4`. Both ends are possible. The errors contribute another
−2 to +2. The smallest gap is 5 − 4 − 2 = −1 and the largest is 5 + 4 + 2 = 11.
You can check the two finishes in the [README](README.md) by substitution.

| Finish | L | R | a | b | T(A) | T(B) | Gap |
|---|---:|---:|---:|---:|---:|---:|---:|
| B wins | 2 | −2 | 1 | −1 | 10003 | 10002 | −1 |
| A wins | −2 | 2 | −1 | 1 | 9997 | 10008 | 11 |
| Tie | 2 | −1 | 1 | −1 | 10003 | 10003 | 0 |

All three outcomes are possible, so the verdict is **UNDECIDED**. The recorded lead of 5 ms
plays no part in the decision.

### Change just the sync

With `--assume s1=2`, R − L lies in [−2, 2] and the gap in [1, 9]. Even the smallest gap is
positive, so **A_PROVEN** follows. At 3 ms the tie in the last row returns.

Adding ranges worked because the extremes can occur together. On a single clock, L and R would
be the same variable and cancel even with 50 ms of uncertainty. Conversely, two clocks seeing
one flash must agree on its true time. Even events outside the query can restrict the answer.

## How a chain proves a bound

The graph has a point for each correction and each true time, plus a reference point ZERO.
A clock and an event with the same spelling have different points. Every measurement limits
a difference `lo <= y - x <= hi`.

| Measurement | x | y | Limits |
|---|---|---|---|
| Clock | ZERO | Its correction | Correction interval |
| Observation | Clock correction | Event time | Reading minus error to reading plus error |
| Sync | Source correction | Target correction | Sync range |

Draw an arrow from x to y with weight hi, meaning y is at most x + hi. The reverse arrow weighs
−lo, since `x - y <= -lo`. These are **difference constraints**. Even parallel arrows keep
their measurement kind, identifier and side so every step traces back to the file.

Follow the arrows from T(B) to T(A) with the 2 ms assumption. Each intermediate quantity
appears once with each sign.

| Step | Inequality | Weight |
|---|---|---:|
| o2, lower | R − T(B) ≤ −(10005 − 1) | −10004 |
| s1, lower | L − R ≤ 2 | 2 |
| o1, upper | T(A) − L ≤ 10000 + 1 | 10001 |
| Sum | T(A) − T(B) ≤ −1 | −1 |

Multiplying by −1 reverses the inequality, giving gap ≥ 1. In the other direction, o1 lower,
s1 upper and o2 upper sum to −9999 + 2 + 10006 = 9, giving gap ≤ 9. This cancellation works
along any connected path. The path with the smallest total weight gives the strongest bound.

### Finding a path or a contradiction

Bellman–Ford handles negative weights. Starting with distance zero at the source, the solver
scans all arrows repeatedly. Whenever an arrow from x offers a shorter route to y, it records
the new distance `d(x) + weight` and remembers that arrow. Tracing these arrows backwards
recovers the chain in reverse order.

A path that returns to its start cancels every quantity. A **negative cycle** would prove that
zero is at most a negative number. In [contradiction.json](examples/contradiction.json),
the right clock gives R ≤ 2, the sync gives L − R ≤ −10 and the left clock gives −L ≤ 2.
Adding them gives 0 ≤ −6. These measurements alone prove **INCONSISTENT**.

Without a negative cycle, removing loops cannot increase a path's weight. A shortest route
therefore needs at most n − 1 arrows for n points. Each scan covers at least one more arrow
along such a route. If a distance can still improve after n − 1 scans, following predecessors
leads into a negative cycle. Every clock connects both ways to ZERO and every event to a clock,
so any conflict is reachable. The solver need only find one.

### Why the distances themselves are evidence

Once no distance can improve, every arrow satisfies `d(y) - d(x) <= weight`. These are exactly
the inequalities we need. Subtracting d(ZERO) from every distance makes the reference zero and
preserves each difference. The resulting corrections and times form a scenario.

Under the 2 ms assumption, starting at B reaches R at −10004. From R, the sync reaches L and
the clock bound reaches ZERO, both at −10002. From L, o1 reaches A at −1.

| Values | ZERO | L | R | T(A) | T(B) | Gap |
|---|---:|---:|---:|---:|---:|---:|
| Distances from B | −10002 | −10002 | −10004 | −1 | 0 | 1 |
| After shifting | 0 | 0 | −2 | 10001 | 10002 | 1 |
| Distances from A | −9997 | −9999 | −9997 | 0 | 9 | 9 |
| After shifting | 0 | −2 | 0 | 9997 | 10006 | 9 |

The chain rules out anything below 1 and the first scenario reaches 1. The other pair does the
same for 9. These are the exact endpoints.

All weights are integers. Sums, comparisons and shifting need no rounding. Even the intermediate
gaps have integer witnesses. To require gap g, add A → B of weight g and B → A of weight −g.
Split any closed walk at repeated points into cycles with no repetition except the return to
the start. One such cycle using both new arrows weighs zero. One using just the first weighs
at least g − lower, and one using just the second weighs at least upper − g. Neither can be
negative for a gap in range. The distance construction works again. The solver does this at
g = 0 to find a tie witness. The extra arrows never appear as measurements in a certificate.

## Checking the answer

For a consistent race, the signs of the endpoints select the row of [SPEC.md](SPEC.md) §4.
A positive lower bound proves A, a negative upper bound proves B, and two zeros prove a tie.
A single zero allows that tie and one winner. A range crossing zero allows all three outcomes.

The verifier checks the ordered query, rebuilds each named inequality from the race and checks
the endpoints, continuity and sum of each chain. A chain alone could give a loose bound.
To prove tightness it checks every scenario against every original interval, including unused
clocks and events outside the query. The scenarios must reach both endpoints and include a tie
exactly when required. The verdict must then match the signs above. For a conflict, a closed
chain with strictly negative sum suffices. Different proofs of the same answer can pass.

`audit` runs this check before reporting. A failed self-check stops the answer. A malformed
certificate is an input error, while a well-formed proof with a false claim is rejected. For example,
raising the lower bound to 2 leaves the chain sum at −1, so verification returns `R_CHAIN_WEIGHT`.

### Finding the sync threshold

`threshold` replaces one sync by [−k, k]. Increasing k only adds scenarios. A binary search
finds the first consistent limit m. Below m a contradiction proves no winner. A second search
can find the first loss of a proven win. At k = 2 × 10¹², twice the correction limit, the
sync restricts nothing.

For the photo finish, m is 0. The certificate at 2 and the tie at 3 establish **AT_MOST**.
The application checks the counterexample at the next limit, a scenario at m and, if m is positive,
a conflict at m − 1. A win at the widest limit gives **ALWAYS**, a conflict there gives
**INCONSISTENT**, and no proven win at m gives **NEVER**. Use `verify --assume` with the certificate's
own limit to check it against the original file.

## Where the responsibilities sit

Imports may stay within a layer or go inward. The [architecture tests](tests/architecture/test_layers.py)
follow indirect imports as well.

| Layer | May use inside the project | Responsibility |
|---|---|---|
| CLI | Adapters, application, domain | Arguments, wiring, exit codes |
| Adapters | Application, domain | Bounded reads, strict JSON, proof files and reports |
| Application | Domain | Audit, verify, threshold and evidence checks |
| Domain | Domain | Model, inequalities, solver, verdict, certificates and verifier |

The CLI parses the assumption before opening a file. The adapters check file limits and syntax,
duplicate keys, values and race rules in that order. The application resolves the sync before
calling the certificate reader. That small interface lets it control the order without knowing
how to open a file. The domain does no I/O. Its verifier imports only the model and certificate
types from the product. It derives inequalities and verdicts separately from the solver side.

## Limits of the model

Drift would require a correction that varies with time. Probabilities would require a distribution
over scenarios. Separate starts change the question to elapsed time, and two queried events cannot
describe a whole ranking. Closed, bounded intervals in whole milliseconds let the certificate show
actual extremes. An open or unbounded interval could lack an attainable endpoint. A proof establishes
what follows from the supplied data. It carries no signature or evidence of honest measurement.
