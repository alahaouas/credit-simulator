# TODO — Backlog (Security, Auto-Testing & Code Improvements)

Tracked follow-up items from the December 2026 codebase review (P0/P1 items were resolved in `fix/security-bugs-and-api-tests`; P2 and infrastructure items are tracked below).

---

## Security & Infrastructure

- [x] **Add Python dependency vulnerability audit to CI** — [`.github/workflows/ci.yml`](.github/workflows/ci.yml)
  - Runs `pip-audit` in the `Python — ruff + pytest` job alongside `npm audit --audit-level=high` in `web/`.
- [ ] **Upgrade production CSP away from `'unsafe-inline'`** — [`web/next.config.mjs`](web/next.config.mjs)
  - Evaluate per-request nonce-based `script-src` in `web/middleware.ts` to eliminate `'unsafe-inline'` in production.

---

## Auto-Testing & CI

- [ ] **Check TypeScript response types against the OpenAPI schema** — [`web/lib/api.ts`](web/lib/api.ts)
  - Every route now declares a `response_model`, enforced by `tests/api/test_openapi_contract.py`. Remaining: generate/verify TypeScript response types from `/api/openapi.json` (or run a live-backend Playwright smoke spec) so frontend mocks cannot drift from FastAPI again.
- [x] **Add unit tests for client-side financial calculators** — `web/lib/calculators.ts`, `web/lib/calculators.test.ts`
  - Extracted pure math from `EarlyRepaymentPanel`, `RefinancingBreakEvenPanel`, `OpportunityCostPanel`, and `PurchaseTaxPanel` into `web/lib/calculators.ts` with `node --test` unit tests (`npm run test:unit` in CI).
- [ ] **Test the Supabase Edge Function handler** — [`supabase/functions/rate-alerts/index.ts`](supabase/functions/rate-alerts/index.ts)
  - The pure helpers in `logic.ts` are covered by `logic.test.ts`, run with `node --test` in CI. Remaining: the request handler, in particular per-alert error isolation and no cooldown when no email was sent.
- [x] **Deduplicate Next.js CI builds** — [`.github/workflows/ci.yml`](.github/workflows/ci.yml), [`web/playwright.config.ts`](web/playwright.config.ts)
  - `Web — lint + typecheck + build` uploads `web/.next` via artifact and `Web — Playwright E2E` downloads it and runs `npm run start` (`PLAYWRIGHT_SKIP_BUILD=1`), eliminating the duplicate build.
- [ ] **Track `slowapi` Python 3.16 deprecation warning**
  - `slowapi` calls `asyncio.iscoroutinefunction` (deprecated in Python 3.15, slated for removal in 3.16); upgrade once an upstream fix lands.

---

## Code Improvements

- [ ] **Drop the Python fallback of `GET /api/simulations/stats`** — [`api/routes/history.py`](api/routes/history.py)
  - The aggregation moved to `get_user_simulation_stats` (`010_simulation_stats_rpc.sql`). Once that migration is applied in production, remove the Python scan, so there is one calculation to maintain.
- [x] **Deduplicate `fetch` + `ApiError` boilerplate in `web/lib/api.ts`** — [`web/lib/api.ts`](web/lib/api.ts)
  - Extracted shared `apiFetch<T>(path, options)` helper with `AbortSignal.timeout(...)`.
- [x] **Deduplicate UI helpers across result panels** — [`web/components/PanelStat.tsx`](web/components/PanelStat.tsx), [`web/lib/calculators.ts`](web/lib/calculators.ts)
  - Extracted shared `fmtCurrency()`, `PANEL_INPUT_CLASS`, and `<PanelStat>`.
- [ ] **Add consistent `require_db` dependency across `api/routes/*.py`** — [`api/routes/history.py`](api/routes/history.py), [`api/routes/preferences.py`](api/routes/preferences.py)
  - Standardize `if db is None: raise HTTPException(503)` via a single FastAPI dependency instead of per-route checks.
