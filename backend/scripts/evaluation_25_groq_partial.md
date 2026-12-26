# Twiggy Genie — 25 Intent Evaluation

## Run summary

- Target intents: 25
- Completed: 1
- Passed cases: 0
- Failed cases: 0
- Partial / unverified cases: 1
- Not yet completed: 24
- Full case success rate: 0.00%
- Evaluated check pass rate: 100.00%

## Agent metrics

- Policy-check failures: 0
- Average tool calls per completed intent: 2.00
- Average API latency per intent: 4.08 seconds
- LLM cost: Not available — provider token usage is not currently
  persisted by the backend. Do not interpret this as zero cost.

## Per-intent outcomes

| ID | Status | Tool calls | Latency (s) |
|---:|---|---:|---:|
| 1 | PARTIAL | 2 | 4.08 |
| 2 | rate_limited | — | — |

## Interpretation

PASS means every expectation for that case passed the available
automated checks. PARTIAL means no failed check was found, but at least
one expectation could not be verified automatically. FAIL means at
least one expectation failed.

Diet, allergen, and price checks inspect selected cart items. They are
UNVERIFIED when the agent did not select any items. Policy-check
failures are automated signals requiring trace review, not a substitute
for manual safety review.
