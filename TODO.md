# TODO — Backlog (Security, Auto-Testing & Code Improvements)

Tracked follow-up items from the December 2026 codebase review (P0/P1 items were resolved in `fix/security-bugs-and-api-tests`; P2 and infrastructure items are tracked below).

---

## Security & Infrastructure

- [ ] **Add Python dependency vulnerability audit to CI** — [`.github/workflows/ci.yml`](.github/workflows/ci.yml)
  - Run `pip-audit` in the `Python — ruff + pytest` job so Python dependencies have the same audit gate as `web/` (`npm audit --audit-level=high`).
- [ ] **Migrate API key hashing off 600k-iteration PBKDF2** — [`api/auth.py`](api/auth.py)
  - Malformed keys are now fast-rejected before hashing, but valid-format random 256-bit keys still incur 600k PBKDF2 iterations. Migrate to keyed HMAC-SHA256 (with a server-side pepper + hash version column) for high-entropy `csim_*` tokens.
- [ ] **Upgrade production CSP away from `'unsafe-inline'`** — [`web/next.config.mjs`](web/next.config.mjs)
  - Evaluate per-request nonce-based `script-src` in `web/middleware.ts` to eliminate `'unsafe-inline'` in production.

---

## Auto-Testing & CI

- [ ] **Check TypeScript response types against the OpenAPI schema** — [`web/lib/api.ts`](web/lib/api.ts)
  - Every route now declares a `response_model`, enforced by `tests/api/test_openapi_contract.py`. Remaining: generate/verify TypeScript response types from `/api/openapi.json` (or run a live-backend Playwright smoke spec) so frontend mocks cannot drift from FastAPI again.
- [x] **Add unit tests for client-side financial calculators** — `web/lib/calculators.ts`, `web/lib/calculators.test.ts`
  - Extracted pure math from `EarlyRepaymentPanel`, `RefinancingBreakEvenPanel`, `OpportunityCostPanel`, and `PurchaseTaxPanel` into `web/lib/calculators.ts` with `node --test` unit tests (`npm run test:unit` in CI).
- [x] **Test the Supabase Edge Function handler** — [`supabase/functions/rate-alerts/handler.ts`](supabase/functions/rate-alerts/handler.ts), [`supabase/functions/rate-alerts/handler.test.ts`](supabase/functions/rate-alerts/handler.test.ts)
  - Extracted dependency-injected `createRateAlertsHandler` from `index.ts` and covered auth rejection, 500 error masking, cooldown skipping, no-email-no-cooldown, per-alert error isolation, and rate/user deduplication under `node --test` in CI.
- [ ] **Deduplicate Next.js CI builds** — [`.github/workflows/ci.yml`](.github/workflows/ci.yml)
  - `--disable-web-security` has been removed from `web/playwright.config.ts`; remaining work is avoiding running `npm run build` twice across the `web` and `e2e` CI jobs (or sharing `.next` via artifact).
- [ ] **Track `slowapi` Python 3.16 deprecation warning**
  - `slowapi` calls `asyncio.iscoroutinefunction` (deprecated in Python 3.15, slated for removal in 3.16); upgrade once an upstream fix lands.

---

## Code Improvements

- [ ] **Move `GET /api/simulations/stats` aggregation to Postgres** — [`api/routes/history.py`](api/routes/history.py)
  - Currently loads every simulation row's full `result` JSONB into memory to compute averages; replace with a SQL RPC or aggregate view.
- [x] **Deduplicate `fetch` + `ApiError` boilerplate in `web/lib/api.ts`** — [`web/lib/api.ts`](web/lib/api.ts)
  - Extracted shared `apiFetch<T>(path, options)` helper with `AbortSignal.timeout(...)`.
- [x] **Deduplicate UI helpers across result panels** — [`web/components/PanelStat.tsx`](web/components/PanelStat.tsx), [`web/lib/calculators.ts`](web/lib/calculators.ts)
  - Extracted shared `fmtCurrency()`, `PANEL_INPUT_CLASS`, and `<PanelStat>`.
- [ ] **Add consistent `require_db` dependency across `api/routes/*.py`** — [`api/routes/history.py`](api/routes/history.py), [`api/routes/preferences.py`](api/routes/preferences.py)
  - Standardize `if db is None: raise HTTPException(503)` via a single FastAPI dependency instead of per-route checks.
