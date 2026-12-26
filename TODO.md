# TODO — Backlog (Security, Auto-Testing & Code Improvements)

Tracked follow-up items from the December 2026 codebase review (P0/P1 items were resolved in `fix/security-bugs-and-api-tests`; P2 and infrastructure items are tracked below).

---

## Manual steps (repository owner)

These need access to a dashboard, or a check on the live site. No pull request can do them.

### Urgent: the live site is down for simulations

- [ ] **Reinstall Upstash Redis and redeploy.** Since at least 2026-12-26, every rate-limited endpoint (simulations, heatmap, share links, live rates) returns a 500, because the Redis database behind the rate limiter no longer exists.
  1. Vercel → **Storage** → **Upstash for Redis**: create a database on the free plan, in Frankfurt, and connect it to `credit-simulator` for Production and Preview.
  2. Check that `REDIS_URL` now has the new address. If `RATE_LIMIT_STORAGE_URL` is also set, remove or update it, because it takes priority.
  3. Redeploy production, then run a simulation on the live site.

### Deployments

- [ ] **Re-enable and run "Deploy to Supabase"** (GitHub → Actions). It is disabled and last ran on 2026-09-10. Until it runs, the rate-alert fixes and the migration `010_simulation_stats_rpc.sql` are not live.
- [ ] **Decide whether "Supabase Keep-Alive" should also be re-enabled.** It is disabled too.
- [ ] **Allow `/auth/callback**` in Supabase** (Auth → URL Configuration → Redirect URLs), needed before any page links to `/auth?next=...`. See [`docs/supabase-setup.md`](docs/supabase-setup.md).

### Checks on the live site, once simulations work again

- [ ] **History:** sign in, run a simulation from the form, and check that it appears in `/history`.
- [ ] **Share links:** share that simulation, reload `/history`, and check that the link and its Revoke button are still there.
- [ ] **Rate alerts:** after the Supabase deploy, read the `rate-alerts` function's logs after its next daily run (09:00 UTC).
- [ ] **Dependabot:** on the next patch or minor pull request, check that the auto-merge workflow runs and that GitHub accepts the merge.

### Decisions

- [ ] **Euro rate series.** The live rates for FR, DE, ES, IT and PT use the ECB series for loans fixed for one year or less (code `F`). For long fixed-rate mortgages, the series over 10 years (`P`) fits better: for France in October 2026, 3.24% instead of 3.90%. This also decides when rate alerts are sent.
- [ ] **UK rate series.** `IUMTLMV` is a revert-to-rate, the variable rate borrowers move to after their initial deal (6.73% in November 2026), not the rate on new mortgages. Keep it, or choose a series for new fixed-rate loans.
- [ ] **What the API should do when Redis is unreachable.** Today it fails with a 500. Options: answer 503 with a clear message, or fall back to a per-instance limit so that simulations keep working with weaker protection.

---

## Security & Infrastructure

- [x] **Add Python dependency vulnerability audit to CI** — [`.github/workflows/ci.yml`](.github/workflows/ci.yml)
  - Runs `pip-audit` on the project's dependencies in the `Python — ruff + pytest` job. See [`docs/dependency-audit-gate.md`](docs/dependency-audit-gate.md).

---

## Auto-Testing & CI

- [x] **Add unit tests for client-side financial calculators** — `web/lib/calculators.ts`, `web/lib/calculators.test.ts`
  - Extracted pure math from `EarlyRepaymentPanel`, `RefinancingBreakEvenPanel`, `OpportunityCostPanel`, and `PurchaseTaxPanel` into `web/lib/calculators.ts` with `node --test` unit tests (`npm run test:unit` in CI).
- [x] **Test the Supabase Edge Function handler** — [`supabase/functions/rate-alerts/handler.ts`](supabase/functions/rate-alerts/handler.ts), [`supabase/functions/rate-alerts/handler.test.ts`](supabase/functions/rate-alerts/handler.test.ts)
  - Extracted dependency-injected `createRateAlertsHandler` from `index.ts` and covered auth rejection, 500 error masking, cooldown skipping, no-email-no-cooldown, per-alert error isolation, and rate/user deduplication under `node --test` in CI.
- [ ] **Track `slowapi` Python 3.16 deprecation warning**
  - `slowapi` calls `asyncio.iscoroutinefunction` (deprecated since Python 3.14, slated for removal in 3.16); upgrade once an upstream fix lands. See [`docs/rate-limiting.md`](docs/rate-limiting.md).

---

## Code Improvements

- [ ] **Drop the Python fallback of `GET /api/simulations/stats`** — [`api/routes/history.py`](api/routes/history.py)
  - The aggregation moved to `get_user_simulation_stats` (`010_simulation_stats_rpc.sql`). Once that migration is applied in production, remove the Python scan, so there is one calculation to maintain.
- [x] **Deduplicate `fetch` + `ApiError` boilerplate in `web/lib/api.ts`** — [`web/lib/api.ts`](web/lib/api.ts)
  - Extracted shared `apiFetch<T>(path, options)` helper with `AbortSignal.timeout(...)`.
- [x] **Deduplicate UI helpers across result panels** — [`web/components/PanelStat.tsx`](web/components/PanelStat.tsx), [`web/lib/calculators.ts`](web/lib/calculators.ts)
  - Extracted shared `fmtCurrency()`, `PANEL_INPUT_CLASS`, and `<PanelStat>`.
