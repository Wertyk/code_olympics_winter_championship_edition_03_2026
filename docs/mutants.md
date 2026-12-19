# Mutation register

See [the test strategy and totals](../TESTING.md) for the run and how to repeat it.

The first run had 170 survivors. Added cases caught 75 of them, including a one-value winning
range, exact ties, a swapped query ending at zero, single-step chains and inconsistent step numbers.

## Survivors

Each row groups mutations with the same explanation. For a key and number below, the full name is
`finishproof.domain.<key>__mutmut_<number>`. The comparison is against the behaviour in [SPEC.md](../SPEC.md).
Sections 5.4 and 8 specify reasons and the detail field but leave the wording open. Some survivors
visibly change that wording. The checks use the facts of the rejection, including relevant names,
quantities and positions, without fixing whole sentences or a step numbering convention.

| Key | Numbers | Why the specified answer is unchanged |
|---|---|---|
| `certificate.x__steps` | 5,9,10 | Only the type error label for an invalid step changes. |
| `certificate.xǁScenariosǁ__post_init__` | 3,7,8 | Only the lower witness type error label changes. |
| `certificate.xǁScenariosǁ__post_init__` | 11,15,16 | Only the upper witness type error label changes. |
| `certificate.xǁScenariosǁ__post_init__` | 20,24,25 | Only the tie witness type error label changes. |
| `certificate.xǁProvenCertificateǁ__post_init__` | 3,7,8 | Only the query type error label changes. |
| `certificate.xǁProvenCertificateǁ__post_init__` | 11,15,16 | Only the verdict type error label changes. |
| `certificate.xǁProvenCertificateǁ__post_init__` | 19,23,24 | Only the gap type error label changes. |
| `certificate.xǁProvenCertificateǁ__post_init__` | 27,31,32 | Only the chain type error label changes. |
| `certificate.xǁProvenCertificateǁ__post_init__` | 35,39,40 | Only the scenario type error label changes. |
| `certificate.xǁProvenCertificateǁ__post_init__` | 42,43,44 | The wrong variant still raises ValueError. |
| `certificate.xǁConflictCertificateǁ__post_init__` | 3,7,8 | Only the query type error label changes. |
| `solver.x__settle` | 5 | Extra passes preserve shortest paths or still expose a negative cycle. |
| `solver.x__relax_all` | 1 | None and False both stop the passes if no distance fell. |
| `solver.x__relax_all` | 2 | Continuing after a stable pass repeats offers that cannot lower a distance. |
| `solver.x__conflict` | 2 | Rotating a closed cycle preserves every step and the negative sum (§5.3). |
| `threshold.x_find_threshold` | 65 | See below. The wider search still finds the first loss of proof. |
| `threshold.x_find_threshold` | 71 | Solving again at the same k gives the same evidence. |
| `threshold.xǁ_Searchǁconsistency` | 26 | Below the minimum there is always a conflict, or None at m = 0. |
| `verdict.x_classify` | 2,3,4 | Reversed bounds still raise ValueError. Only the explanation changes. |
| `verifier.x_verify` | 3,7,8 | Only the type error label for a non-race changes. |
| `verifier.x_verify` | 14,15,16,17,18 | The same non-certificate types still raise TypeError. |
| `verifier.x_verify_scenario` | 3,7,8 | Only the race type error label changes. |
| `verifier.x_verify_scenario` | 11,15,16 | Only the scenario type error label changes. |
| `verifier.x__single_scenario_rejections` | 2,7,8 | A standalone shape check changes only its label. |
| `verifier.x__single_scenario_rejections` | 10,15,16 | A standalone violation changes only its label. |
| `verifier.x__rejections` | 22 | Only the case of the conflict label changes. |
| `verifier.x__unknown_steps` | 6,7 | The step, position and R_UNKNOWN_STEP survive edits to the prose. |
| `verifier.x__open_cycle` | 7,8,9 | Empty conflicts still give R_OPEN_CYCLE with an explanation. |
| `verifier.x__proven_rejections` | 13,22 | Only the case of the lower or upper chain label changes. |
| `verifier.x__proven_rejections` | 46 | A label becomes None. The upper sum and required weight remain. |
| `verifier.x__scenarios` | 3,5,9 | Only the case of the lower, upper or tie label changes. |
| `verifier.x__scenario_shape` | 13,15,27,29 | Only the case of quantity and owner labels changes. |
| `verifier.x__tie` | 21,22,23,24 | A valid gap-zero witness cannot contradict already checked chains. |
| `verifier.x__verdict` | 9,11,12 | Checked chains and attaining witnesses rule out lower > upper. |
| `verifier.x__number` | 10,13 | Only signs of values over 20 digits change, outside file limits. |
| `verifier.x__number` | 11,12 | The two sign tests differ only at zero, which is printed directly. |
| `verifier.x__digits` | 2,5,6,7,8 | No permitted input reaches this large-number formatter. |

For `find_threshold` 65, let m be the first consistent k. This search runs only if m proves a winner.
Its high end already allows a non-win, so it is at least m + 1. Even with m − 1 as the low end,
the first midpoint is at least m. The search cannot probe a negative k or lose the transition.

For the numeric formatting rows, a step weighs at most 2 × 10¹² in absolute value (§§3.1, 5.1).
Even allowing one step per certificate byte gives a sum below 10¹⁸. Scenario differences are at
most 2 × 10¹³. Tests with larger integers exercise the domain beyond the file format.

## Timeouts

These nine mutants timed out. They are counted separately from kills and survivors.

| Key | Numbers | Change |
|---|---|---|
| `solver.x__cycle_before` | 4,13 | A backwards walk follows an arc's end instead of its start. |
| `solver.x__chain` | 7 | The predecessor walk can stay on the same node. |
| `threshold.x__smallest` | 1,5,10 | The binary search can stop narrowing its interval. |
| `verifier.x__digits` | 10,13,14 | The digit loop grows too slowly or stops advancing on huge integers. |
