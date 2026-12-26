# TODO — Backlog (Security, Auto-Testing & Code Improvements)

Tracked follow-up items from the December 2026 codebase review (P0/P1 items were resolved in `fix/security-bugs-and-api-tests`; P2 and infrastructure items are tracked below).

---

## Security & Infrastructure

- [ ] **Fix Dependabot auto-merge workflow (`startup_failure` since Dec 2, 2026)** — [`.github/workflows/dependabot-automerge.yml`](.github/workflows/dependabot-automerge.yml)
  - GitHub now blocks `pull_request_target` by default on public repositories unless an explicit Actions event policy is configured.
  - Options: (a) allow `pull_request_target` in **Repository Settings → Actions → General**, (b) enable `allow_auto_merge` on the repository, or (c) migrate the workflow to `workflow_run` triggered on `CI` completion.
- [ ] **Pin `supabase/setup-cli` version & SHA-pin workflow actions** — [`.github/workflows/deploy-supabase.yml`](.github/workflows/deploy-supabase.yml)
  - Replace `version: latest` with a pinned CLI version, SHA-pin third-party actions, and add an explicit `github.event.workflow_run.event == 'push'` guard in the job condition.
- [ ] **Add Python dependency vulnerability audit to CI** — [`.github/workflows/ci.yml`](.github/workflows/ci.yml)
  - Run `pip-audit` in the `Python — ruff + pytest` job so Python dependencies have the same audit gate as `web/` (`npm audit --audit-level=high`).
- [ ] **Tighten FastAPI CORS methods & headers** — [`api/main.py`](api/main.py)
  - Replace `allow_methods=["*"]` and `allow_headers=["*"]` with explicit allowlists (`GET, POST, PUT, PATCH, DELETE, OPTIONS` and `Authorization, Content-Type, X-Api-Key`) while `allow_credentials=True`.
- [ ] **Escape SQL `ILIKE` `_` wildcard & validate `cursor` timestamp** — [`api/routes/history.py`](api/routes/history.py)
  - Escape `_` in the `search` filter (matched by `\w` in `re.sub(r"[^\w\s-]", "", ...)`) and validate `cursor` as ISO-8601 before querying PostgREST so malformed cursors return 422 instead of 500.
- [ ] **Migrate API key hashing off 600k-iteration PBKDF2** — [`api/auth.py`](api/auth.py)
  - Malformed keys are now fast-rejected before hashing, but valid-format random 256-bit keys still incur 600k PBKDF2 iterations. Migrate to keyed HMAC-SHA256 (with a server-side pepper + hash version column) for high-entropy `csim_*` tokens.
- [ ] **Upgrade production CSP away from `'unsafe-inline'`** — [`web/next.config.mjs`](web/next.config.mjs)
  - Evaluate per-request nonce-based `script-src` in `web/middleware.ts` to eliminate `'unsafe-inline'` in production.

---

## Auto-Testing & CI

- [ ] **Add FastAPI `response_model` schemas & OpenAPI-driven TS contract check** — `api/routes/*.py`, [`web/lib/api.ts`](web/lib/api.ts)
  - Declare explicit Pydantic `response_model`s on all routes and generate/verify TypeScript response types from `/api/openapi.json` (or run a live-backend Playwright smoke spec) so frontend mocks cannot drift from FastAPI again.
- [x] **Add unit tests for client-side financial calculators** — `web/lib/calculators.ts`, `web/lib/calculators.test.ts`
  - Extracted pure math from `EarlyRepaymentPanel`, `RefinancingBreakEvenPanel`, and `OpportunityCostPanel` into `web/lib/calculators.ts` with `node --test` unit tests (`npm run test:unit` in CI).
- [ ] **Add automated tests for the Supabase Edge Function** — [`supabase/functions/rate-alerts/index.ts`](supabase/functions/rate-alerts/index.ts)
  - Add `deno test` coverage for `timingSafeEqualStr`, `parseFractionToMicros`, `parsePercentToMicros`, cooldown skipping, and per-alert error isolation.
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
- [ ] **Remove unused `_BOE_URL` dead constant** — [`src/credit_simulator/fetcher.py`](src/credit_simulator/fetcher.py)
  - Module-level `_BOE_URL` (lines 30–35) is never referenced; `_fetch_boe()` defines its own CSV endpoint inline.
- [ ] **Add consistent `require_db` dependency across `api/routes/*.py`** — [`api/routes/history.py`](api/routes/history.py), [`api/routes/preferences.py`](api/routes/preferences.py)
  - Standardize `if db is None: raise HTTPException(503)` via a single FastAPI dependency instead of per-route checks.
