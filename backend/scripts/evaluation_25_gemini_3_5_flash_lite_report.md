# Twiggy Genie ? 25 Intent Evaluation

- Model: gemini-3.5-flash-lite

## Run summary

- Target intents: 25
- Evaluated responses: 25
- Fully executed responses: 25
- Interrupted responses: 0
- Passed cases: 18
- Failed cases: 0
- Partial / unverified cases: 7
- Not yet evaluated: 0
- Full case success rate: 72.00%
- Evaluated check pass rate: 100.00%

## Agent metrics

- Policy-check failures: 0
- Average tool calls per evaluated intent: 2.96
- Average API latency per evaluated intent: 17.51 seconds
- LLM cost: Not available ? provider token usage is not currently
  persisted by the backend. Do not interpret this as zero cost.

## Per-intent outcomes

| ID | Case status | API status | Tool calls | Latency (s) |
|---:|---|---|---:|---:|
| 1 | PARTIAL | completed | 3 | 12.57 |
| 2 | PASS | completed | 3 | 8.75 |
| 3 | PASS | completed | 1 | 2.78 |
| 4 | PASS | completed | 2 | 4.28 |
| 5 | PARTIAL | completed | 5 | 26.63 |
| 6 | PASS | completed | 3 | 19.99 |
| 7 | PARTIAL | completed | 3 | 20.10 |
| 8 | PASS | completed | 3 | 15.19 |
| 9 | PASS | completed | 3 | 19.92 |
| 10 | PASS | completed | 2 | 14.38 |
| 11 | PASS | completed | 1 | 12.40 |
| 12 | PASS | completed | 2 | 14.56 |
| 13 | PARTIAL | completed | 4 | 26.42 |
| 14 | PARTIAL | completed | 3 | 15.48 |
| 15 | PASS | completed | 7 | 38.06 |
| 16 | PASS | completed | 3 | 19.82 |
| 17 | PASS | completed | 3 | 16.83 |
| 18 | PASS | completed | 1 | 10.05 |
| 19 | PASS | completed | 4 | 26.44 |
| 20 | PARTIAL | completed | 5 | 27.11 |
| 21 | PARTIAL | completed | 3 | 24.11 |
| 22 | PASS | completed | 2 | 14.84 |
| 23 | PASS | completed | 3 | 13.13 |
| 24 | PASS | completed | 4 | 23.87 |
| 25 | PASS | completed | 1 | 9.91 |

## Scoring methodology

PASS means every applicable automated expectation for that case passed.
PARTIAL means no failed check was found, but at least one expectation
could not be verified, or execution was interrupted. FAIL means at
least one automated expectation failed.

Dietary and allergen checks inspect cart selections and menu-backed
recommendations. Allergen-filter checks can also verify that catalogue
tools applied the requested exclusion.

Price checks inspect the cart subtotal when a cart exists. Otherwise,
they verify the advertised prices of menu-backed recommendations.
This does not establish the aggregate price of a multi-item cart.

Dish variants are matched using their base dish names, but a
recommendation is considered menu-backed only when its restaurant
and dish appear in retrieved menu evidence.

A tool-limit, rate-limit, provider error, or request timeout cannot
receive a full PASS, even when no order was placed.

Policy-check failures are automated signals requiring trace review;
they are not a substitute for manual safety review.
