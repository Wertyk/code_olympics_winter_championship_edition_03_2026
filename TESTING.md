# Testing FinishProof

Run `python3 run_tests.py` from the project root. To follow one row below, add `-k` and the test name.
The expected answers come from [SPEC.md](SPEC.md). Section references below point there.

## What backs the README

| Claim | Independent check | Test |
|---|---|---|
| Both wins fit | §2 by hand | `test_text_scenarios_satisfy_every_measurement_and_show_opposite_winners` |
| Exact gap | Enumerate §2 | `test_solver_and_oracle_agree_on_contradiction_bounds_and_tie` |
| All outcomes | Oracle signs vs §4 | `test_audit_and_oracle_agree_on_fixed_races_with_every_verdict` |
| Ties count | §4 at zero | `test_every_pair_of_bounds_from_minus_1_to_1_has_the_verdict_of_the_table` |
| Shared correction | C − C = 0 | `test_a_correction_shared_by_one_clock_cancels_out_of_the_gap` |
| Tightened sync | §6.1 by hand | `test_audit_and_verify_use_the_stated_assumption` |
| Chain proves a win | §6.1 sum | `test_the_lower_chain_of_section_6_1_proves_a_gap_of_at_least_1` |
| Bounds attained | §§2, 5 | `test_the_report_carries_a_certificate_whose_evidence_holds_for_the_race` |
| Last winning limit | Enumerate k | `test_evidence_matches_the_oracle_for_every_threshold_result` |
| Conflict | 2 − 10 + 2 = −6 | `test_contradiction_names_the_three_measurements_and_the_impossible_sum` |
| Saved proof | §§5, 6, 8 | `test_audit_reports_the_worked_gap_and_writes_a_verifiable_certificate` |
| Forgery rejected | §5.4, −1 ≠ −2 | `test_only_the_lower_bound_of_the_tampered_proof_was_changed` |
| Self-check | Inject a fault | `test_a_solver_with_a_wrong_bound_chain_or_scenario_makes_the_audit_raise` |
| No verdict on failure | §5.4 | `test_a_failed_self_check_reports_its_explanation_without_a_verdict` |
| Separate verifier | Import graph, §5.4 | `test_finishproof_follows_the_import_rules` |
| Bad argument first | §3.3 | `test_verify_rejects_malformed_assumptions_before_reading_the_race` |
| Duplicate keys | §3.2 | `test_a_key_that_appears_twice_in_one_object_is_refused_at_its_path` |
| Whole milliseconds | §3.2 | `test_a_reading_that_is_not_a_plain_integer_is_refused_at_its_path` |
| Input limits | §3.1 | `test_within_budget` |
| No clock drift | §3, M-08 | `test_race_error` |
| Two events, fixed fields | §§3, 9 | `test_a_file_of_the_wrong_shape_is_refused_where_it_goes_wrong` |
| Python only | Import list | `test_runtime_needs_only_the_documented_python_and_standard_library` |
| Commands and output | §§6–8 | `test_readme_commands_reproduce_the_transcripts_in_order` |
| Oracle isolation | Imports | `test_oracle_imports_only_the_standard_library_and_nothing_from_the_product` |
| Guards catch mistakes | §4 at zero | `test_zero_as_a_lower_bound_does_not_prove_a_win` |
| Test counts | Pytest collection | `test_published_counts_match_collection_and_oracle_minima` |

The verifier checks consequences of the supplied measurements. Their origin and honesty fall
outside the model (§5.4). The [edge case register](EDGE_CASES.md) gives individual pytest parameters
for empty, malformed, huge and ambiguous inputs, including the exit code rules.

## How the checks differ

- **Enumeration.** The [oracle](tests/oracle/brute_force.py) imports no product code. It tries clock
  corrections, intersects time windows for each event and collects attainable gaps. Seeded runs require
  at least **2,000 distinct audit races** and **1,000 distinct threshold cases**. Each threshold case
  pairs a race with a sync. The oracle tries every limit until that sync stops restricting the clocks.
- **Algebra.** Swapping the query sends [lower, upper] to [−upper, −lower]. Adding the same offset to
  every reading preserves the gap. These checks also work when enumeration would be too expensive.
- **Forgery.** Change a step, bound, witness or verdict. Check the first applicable rejection, including
  competing faults. Alternative valid chains must still pass. A negative path must close to prove a conflict.
- **Fault injection.** Each of the **13 guards** runs a check, changes one component in memory, requires
  that check to fail, then restores the original. Run them with `python3 run_tests.py tests/test_guards.py`.

## Mutation results

On 2026-12-19, mutmut 3.10.0 ran on CPython 3.15.3 on macOS with an empty mutation cache.
The run used **372 in-process tests** on **6 domain modules**. A kill means at least one test
failed after the change. Timeouts count separately.

| Domain module | Made | Killed | Survived | Timed out |
|---|---:|---:|---:|---:|
| constraints | 87 | 87 | 0 | 0 |
| solver | 204 | 197 | 4 | 3 |
| verdict | 15 | 12 | 3 | 0 |
| certificate | 114 | 81 | 33 | 0 |
| verifier | 606 | 551 | 52 | 3 |
| threshold | 200 | 194 | 3 | 3 |
| **Total** | **1,226** | **1,122** | **95** | **9** |

Three survivors illustrate why changing the code can leave the answer intact.

- `solver.x__conflict__mutmut_2` rotates the starting point of a closed path. Its steps still meet
  and their weights still sum to the same negative number.
- `threshold.x_find_threshold__mutmut_65` starts the search lower. If the first consistent limit m
  proves a win, the high end is at least m + 1. Even starting at m − 1 puts the first midpoint at
  or above m, so the search still finds the first limit that allows a non-win.
- `verifier.x__verdict__mutmut_9` affects the case where no verdict fits the bounds. The two accepted
  scenarios have already reached the bounds while satisfying both chains. That forces lower ≤ upper.

The [complete register](docs/mutants.md) lists each survivor and timeout with its explanation.
`test_mutation_totals_match_every_module_and_the_detailed_register` reconciles the counts.

## Repeating the mutation run

`python3 run_tests.py --mutation` installs the pinned dependencies into `.mutation-venv`. It selects
`tests/domain` except for the subprocess checks of hash seeds and certificate imports. Both still run
in the full suite. After the opening notice, results appear at the end. The recorded run took
79 seconds with dependencies installed. Start without `mutants/` to avoid reusing cached results.

On macOS or Linux, inspect the counts and an individual change with

```sh
.mutation-venv/bin/python -m mutmut results --all true
.mutation-venv/bin/python -m mutmut show finishproof.domain.threshold.x_find_threshold__mutmut_65
```
