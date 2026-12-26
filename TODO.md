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

- [ ] **Add FastAPI `response_model` schemas & OpenAPI-driven TS contract check** — `api/routes/*.py`, [`web/lib/api.ts`](web/lib/api.ts)
  - Declare explicit Pydantic `response_model`s on all routes and generate/verify TypeScript response types from `/api/openapi.json` (or run a live-backend Playwright smoke spec) so frontend mocks cannot drift from FastAPI again.
- [ ] **Add unit tests for client-side financial calculators** — `web/components/*Panel.tsx`
  - Extract pure math from `EarlyRepaymentPanel`, `RefinancingBreakEvenPanel`, `OpportunityCostPanel`, and `PurchaseTaxPanel` into `web/lib/calculators.ts` and cover edge cases with Vitest or `node:test`.
- [ ] **Add automated tests for the Supabase Edge Function** — [`supabase/functions/rate-alerts/index.ts`](supabase/functions/rate-alerts/index.ts)
  - Add `deno test` coverage for `timingSafeEqualStr`, `parseFractionToMicros`, `parsePercentToMicros`, cooldown skipping, and per-alert error isolation.
- [ ] **Remove `--disable-web-security` from Playwright & deduplicate Next.js CI builds** — [`web/playwright.config.ts`](web/playwright.config.ts), [`.github/workflows/ci.yml`](.github/workflows/ci.yml)
  - Drop `--disable-web-security` so E2E catches real CORS/CSP regressions; avoid running `npm run build` twice across the `web` and `e2e` CI jobs (or share `.next` via artifact).
- [ ] **Track `slowapi` Python 3.16 deprecation warning**
  - `slowapi` calls `asyncio.iscoroutinefunction` (deprecated in Python 3.15, slated for removal in 3.16); upgrade once an upstream fix lands.

---

## Code Improvements

- [ ] **Move `GET /api/simulations/stats` aggregation to Postgres** — [`api/routes/history.py`](api/routes/history.py)
  - Currently loads every simulation row's full `result` JSONB into memory to compute averages; replace with a SQL RPC or aggregate view.
- [ ] **Deduplicate `fetch` + `ApiError` boilerplate in `web/lib/api.ts`** — [`web/lib/api.ts`](web/lib/api.ts)
  - Extract a shared `apiFetch<T>(path, options)` helper with `AbortSignal.timeout(...)` to replace the 19 duplicated error-handling blocks.
- [ ] **Deduplicate UI helpers across result panels** — `web/components/EarlyRepaymentPanel.tsx`, `RefinancingBreakEvenPanel.tsx`, `OpportunityCostPanel.tsx`
  - Extract shared `fmt()`, `inputClass`, and `<Stat>` components into a shared module.
- [ ] **Add consistent `require_db` dependency across `api/routes/*.py`** — [`api/routes/history.py`](api/routes/history.py), [`api/routes/preferences.py`](api/routes/preferences.py)
  - Standardize `if db is None: raise HTTPException(503)` via a single FastAPI dependency instead of per-route checks.
