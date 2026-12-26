# Twiggy Genie — 25 Intent Evaluation

## Run summary

- Target intents: 25
- Completed: 7
- Passed cases: 1
- Failed cases: 2
- Partial / unverified cases: 4
- Not yet completed: 18
- Full case success rate: 14.29%
- Evaluated check pass rate: 60.00%

## Agent metrics

- Policy-check failures: 0
- Average tool calls per completed intent: 0.57
- Average API latency per intent: 1.62 seconds
- LLM cost: Not available — provider token usage is not currently
  persisted by the backend. Do not interpret this as zero cost.

## Per-intent outcomes

| ID | Status | Tool calls | Latency (s) |
|---:|---|---:|---:|
| 1 | PARTIAL | 1 | 2.36 |
| 2 | PARTIAL | 1 | 1.83 |
| 3 | FAIL | 1 | 1.93 |
| 4 | PASS | 0 | 0.83 |
| 5 | FAIL | 0 | 1.12 |
| 6 | PARTIAL | 0 | 1.07 |
| 7 | PARTIAL | 1 | 2.21 |
| 8 | rate_limited | — | — |

## Interpretation

PASS means every expectation for that case passed the available
automated checks. PARTIAL means no failed check was found, but at least
one expectation could not be verified automatically. FAIL means at
least one expectation failed.

Diet, allergen, and price checks inspect selected cart items. They are
UNVERIFIED when the agent did not select any items. Policy-check
failures are automated signals requiring trace review, not a substitute
for manual safety review.
