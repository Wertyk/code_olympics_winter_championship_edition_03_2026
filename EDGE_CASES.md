# FinishProof edge cases

Each row names one pytest parameter in [tests/hostile](tests/hostile). Run one with
`python3 run_tests.py tests/hostile -k H-02`. Section numbers refer to [SPEC.md](SPEC.md).
Under §8, input errors exit 2 with empty stdout. Rejections exit 4 with a reason on stdout.
Audit and threshold exit 3 for inconsistent measurements. Other answers exit 0.

## Empty

| ID | Case | Expected result | Test |
|---|---|---|---|
| E-01 | Zero-byte race | `E_EMPTY` §3.3 | `test_race_error` |
| E-02 | Only spaces, tabs and line breaks | `E_EMPTY` §3.3 | `test_race_error` |
| E-03 | Empty object as the race | `E_FIELD` §3.3 | `test_race_error` |
| E-04 | Empty array as the race | `E_TYPE` §3.3 | `test_race_error` |
| E-05 | Query has no entries | `E_TYPE` §3.3 | `test_race_error` |
| E-06 | No observations define the queried events | `E_REFERENCE` §3.3 | `test_race_error` |
| E-07 | Empty certificate after a valid race | `E_EMPTY` §3.3 | `test_proof_input_error` |
| E-08 | No command | Exit 2 §8 | `test_usage_error` |
| E-09 | Valid scenarios but an empty lower chain | `R_BROKEN_CHAIN` §5.4 | `test_proof_rejected` |
| E-10 | Conflict certificate with an empty conflict | `R_OPEN_CYCLE` §5.4 | `test_proof_rejected` |

## Malformed

| ID | Case | Expected result | Test |
|---|---|---|---|
| M-01 | Invalid UTF-8 before the object | `E_ENCODING` §3.3 | `test_race_error` |
| M-02 | UTF-8 byte order mark before a valid race | `E_ENCODING` §3.3 | `test_race_error` |
| M-03 | Trailing comma after a repeated key | `E_JSON` §3.3 | `test_race_error` |
| M-04 | Second object after a complete race | `E_JSON` §3.2–3.3 | `test_race_error` |
| M-05 | Reading is NaN or either infinity | `E_JSON` §3.2–3.3 | `test_reading_error` |
| M-06 | Whole reading written as 1.0 or 1e3 | `E_NUMBER` §3.2–3.3 | `test_reading_error` |
| M-07 | Boolean, quoted number or null reading | `E_TYPE` §3.2–3.3 | `test_reading_error` |
| M-08 | Unknown drift field inside a clock | `E_FIELD` §3.3 | `test_race_error` |
| M-09 | Future version with unfamiliar fields | `E_VERSION` §3.3 | `test_race_error` |
| M-10 | Unit is seconds | `E_UNIT` §3.3 | `test_race_error` |
| M-11 | Observation ID starts with an underscore | `E_ID` §3.3 | `test_race_error` |
| M-12 | Correction runs from 1 down to −1 | `E_INTERVAL` §3.3 | `test_race_error` |
| M-13 | Negative observation error | `E_INTERVAL` §3.3 | `test_race_error` |
| M-14 | Observation names an absent clock | `E_REFERENCE` §3.3 | `test_race_error` |
| M-15 | Sync from a clock to itself | `E_SYNC` §3.3 | `test_race_error` |
| M-16 | Both verification inputs use stdin | Exit 2 §8 | `test_usage_error` |
| M-17 | Audit with `--proof -` | Exit 2 §8 | `test_usage_error` |
| M-18 | Same event twice and missing proof file | `E_QUERY` §3.3 | `test_race_precedes_proof` |
| M-19 | Write the proof over its race | `E_IO` §8 | `test_proof_preserves_race` |
| M-20 | Use a clock ID for a missing sync | `E_REFERENCE` §3.3 | `test_clock_is_not_a_sync` |
| M-21 | Null lower scenario | `E_TYPE` §5.3 | `test_proof_input_error` |
| M-22 | Random text and bytes | Exit 0, 2 or 3 §8 | `test_fuzz_never_crashes` |
| M-23 | Damage generated races | Exit 0, 2 or 3 §8 | `test_fuzz_never_crashes` |
| M-24 | Damage both proof variants | Exit 0, 2 or 4 §8 | `test_fuzz_never_crashes` |
| M-25 | Give `--assume` twice | Exit 2 §8 | `test_usage_error` |
| M-26 | Replace race via `-`, `/dev/stdin`, `/dev/fd/0` | `E_IO` §8 | `test_redirected_race_is_preserved` |
| M-27 | Second object after a pause on non-blocking stdin | `E_JSON` §3.2 | `test_verify_waits_for_eof` |
| M-28 | Unknown sync and absent certificate | `E_REFERENCE` §3.3 | `test_assumption_precedes_proof` |

## Huge

The full race uses 65,536 bytes, 64 clocks and events combined, 256 measurements, a 64-character ID,
and readings of ±10¹². The full proof uses 262,144 bytes and a 5,003-step upper chain.
H-01 through H-03 and H-12 through H-17 include startup in the §3.1 deadlines of 2 seconds for audit and
verify and 10 seconds for threshold. Each slow invalid input goes through all three commands.

The file shapes stop at four levels. A correction is bounded by 10¹², a time by 3 × 10¹² and a gap by
6 × 10¹² in absolute value (§2). H-10 and H-12 therefore check that the depth and number limits let
the input reach the field check and the verifier, respectively.

| ID | Case | Expected result | Test |
|---|---|---|---|
| H-01 | Audit the full race | `A_PROVEN` §3.1, §4 | `test_within_budget` |
| H-02 | Verify the full proof against the full race | `VERIFIED` §3.1, §5.4 | `test_within_budget` |
| H-03 | Full race first allows a tie at 2 × 10¹² | `AT_MOST` §3.1, §7 | `test_within_budget` |
| H-04 | Race one byte over, then much larger | `E_TOO_LARGE` §3.1, §3.3 | `test_one_byte_over` |
| H-05 | Proof one byte over, then much larger | `E_TOO_LARGE` §3.1, §3.3 | `test_one_byte_over` |
| H-06 | 65 clocks and events combined | `E_LIMIT` §3.1, §3.3 | `test_one_over_count` |
| H-07 | Extra sync brings measurements to 257 | `E_LIMIT` §3.1, §3.3 | `test_one_over_count` |
| H-08 | 65-character observation ID | `E_ID` §3, §3.3 | `test_race_limit_error` |
| H-09 | Reading beyond ±10¹² or 60,000 digits | `E_RANGE` §3.1, §3.3 | `test_reading_error` |
| H-10 | Unknown field reaches level 8 | `E_FIELD` §3.1, §3.3 | `test_race_limit_error` |
| H-11 | Same field reaches level 9 | `E_DEPTH` §3.1, §3.3 | `test_race_limit_error` |
| H-12 | Proof claims an upper bound of 10¹³ | `R_CHAIN_WEIGHT` §3.1, §5.4 | `test_proof_number_limit` |
| H-13 | Proof claims 10¹³ + 1 | `E_RANGE` §3.1, §3.3 | `test_proof_number_limit` |
| H-14 | 30,000 nested arrays | `E_DEPTH` §3.1, §3.3 | `test_rejection_time` |
| H-15 | One million digits exceed both file caps | `E_TOO_LARGE` §3.3 | `test_rejection_time` |
| H-16 | Same key appears 10,001 times | `E_DUPLICATE_KEY` §3.3 | `test_rejection_time` |
| H-17 | Long version string with quotes and brackets | `E_TYPE` §3.3 | `test_rejection_time` |

## Ambiguous

| ID | Case | Expected result | Test |
|---|---|---|---|
| A-01 | Two spellings of a nested key, one escaped | `E_DUPLICATE_KEY` §3.3 | `test_race_error` |
| A-02 | Two observations reuse one ID | `E_DUPLICATE_ID` §3.3 | `test_race_error` |
| A-03 | Extra event in a scenario | `R_SCENARIO_SHAPE` §5.4 | `test_proof_rejected` |
| A-04 | Proof answers the reversed query | `R_QUERY` §5.4 | `test_proof_rejected` |
| A-05 | Clocks and events named A and a, zero lead | `A_PROVEN` [1, 1] §2, §4 | `test_gap_and_lead` |
| A-06 | Two readings of A, no recorded lead | `A_PROVEN` [1, 4] §6.6 | `test_gap_and_lead` |
| A-07 | Equal exact readings on one clock | `TIE_PROVEN` [0, 0] §6.3 | `test_gap_and_lead` |
| A-08 | Photo finish at k = 3 | `A_OR_TIE` [0, 10] §6.1 | `test_gap_and_lead` |
| A-09 | Reversed query at k = 2 | `B_PROVEN` [−9, −1] §6.1 | `test_gap_and_lead` |
| A-10 | Two clocks, no flash or sync | `UNDECIDED` [−97, 107] §2, §4 | `test_gap_and_lead` |
| A-11 | A shared flash outside the query | `A_PROVEN` [1, 5] §6.4 | `test_gap_and_lead` |
| A-12 | Sync contradicts the corrections | `INCONSISTENT` §6.5 | `test_gap_and_lead` |
| A-13 | Reverse the query and assume k = 3 | `B_OR_TIE` [−10, 0] §6.1 | `test_reversed_zero_bound` |
| A-14 | Verify the contradiction | `VERIFIED` §5.3, §8 | `test_conflict_verified` |
| A-15 | Both readings use one clock | `ALWAYS` §7 | `test_threshold_evidence` |
| A-16 | First consistent at 3, first tie at 5 | `AT_MOST` 4 §7 | `test_threshold_evidence` |
| A-17 | Lead and both errors equal 1 ms | `NEVER` §7 | `test_threshold_evidence` |
| A-18 | Another sync still contradicts the clocks | `INCONSISTENT` §7 | `test_threshold_evidence` |
| A-19 | 64-character winner, loser A | `A_PROVEN` §4, §6.1 | `test_winner_alias_is_unambiguous` |
| A-20 | `--assume s1=0` | `A_PROVEN` [3, 7] §6.1, §8 | `test_assume_accepts_limits` |
| A-21 | `--assume s1=2000000000000` | `UNDECIDED` [−1, 11] §6.1, §8 | `test_assume_accepts_limits` |
