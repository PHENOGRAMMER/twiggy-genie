# Runtime Validation Report

**Generated**: 2026-12-26T00:33:49.9116517+05:30  
**Target**: `twiggy-genie` local workspace

## Summary

| Step | Status | Exit Code | Details |
|---|---|---:|---|
| Startup | PASS | N/A | Existing frontend at `http://127.0.0.1:5173` and backend `/health` both returned HTTP 200. |
| Frontend build | PASS | 0 | `npm run build` in `frontend`; TypeScript and Vite production build succeeded. |
| Frontend lint | PASS | 0 | `npm run lint` in `frontend`; no lint errors. |
| Backend integration suite | PASS | 0 | `python -m pytest -q` in `backend`; 183 tests passed in 5.07s. |
| Browser flows | PASS | N/A | Integrated browser checks passed for sign-up, sign-in, preferences, address save, theme persistence, and server sign-out (HTTP 204). |
| Live model chat / browser checkout | NOT RUN | N/A | Avoided external model calls and did not place a live order. Equivalent chat/commerce safeguards are covered by backend tests. |

**Overall**: NEEDS_SIGNOFF — all executed checks passed; live model-backed chat and browser-driven checkout were intentionally not exercised.

## Environment

- Docker: UNAVAILABLE — Docker is not installed.
- Node.js: AVAILABLE — v26.13.1.
- Browser: AVAILABLE — VS Code integrated Playwright browser.
- Infrastructure tier: Used the project's configured local PostgreSQL connection; backend tests use per-test transactions and roll back test data.
- Browser tier: Playwright-backed interactive browser checks against the running local app.

## Browser Journeys

- Opened sign-up and sign-in modes and submitted a temporary test account through the live UI.
- Saved and reloaded the test user's profile preferences (vegetarian, Pune, dairy restriction); the workspace displayed the saved values.
- Added a temporary delivery address through the cart panel; the UI confirmed it was saved.
- Signed out and signed back in. The sign-out request returned HTTP 204.
- Toggled night mode on the authentication and workspace screens and verified the selection persisted after reload.
- Deleted the temporary test account and its dependent test data after the checks. The browser was returned to the original light theme.

## Backend Coverage

The 183 passing tests cover authentication and token handling, profile/preferences, catalogue filtering, cart CRUD, address requirements, checkout preview, order placement/tracking/cancellation, high-value confirmation, chat conversation behavior, and consent/prompt-injection safeguards. Order lifecycle tests ran inside isolated test transactions; no live order was left behind.

## Issues Found

| # | Severity | Description | Status |
|---|---|---|---|
| 1 | Medium | UI sign-out previously cleared only the browser token and did not revoke it server-side. | Fixed; browser verified `POST /api/auth/logout` returns 204. |
| 2 | Info | Live model-backed chat and browser-driven order placement were not exercised. | Deliberate gap; backend behavior is covered by the isolated test suite, and no external model call or real order was made. |

## Verdict

```text
environment:
  docker: UNAVAILABLE — Docker is not installed
  node: AVAILABLE — v26.13.1
  playwright: AVAILABLE — integrated browser used
  infra-tier: FALLBACK(local configured PostgreSQL) — Docker unavailable; tests rolled back their transactions
  browser-tier: PRIMARY(Playwright)
startup: PASS — existing local frontend and backend; frontend and /health returned HTTP 200
integration: PASS — exit_code: 0, passed: 183, failed: 0, skipped: 0
e2e: PARTIAL — interactive assertions passed; live LLM chat and real order were not run
overall: NEEDS_SIGNOFF — live model-backed ordering path remains unverified
```
