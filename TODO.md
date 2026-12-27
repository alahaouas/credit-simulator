# TODO — Backlog (Security, Auto-Testing & Code Improvements)

Tracked follow-up items from the December 2026 codebase review (P0/P1 items were resolved in `fix/security-bugs-and-api-tests`; P2 and infrastructure items are tracked below).

---

## Manual steps (repository owner)

These need access to a dashboard, or a check on the live site. No pull request can do them.

### Keep the live site up

- [x] **Re-enable "Supabase Keep-Alive".** Done on 2026-12-27; it runs daily. Supabase pauses a free project after a week without activity, and GitHub disables scheduled workflows after 60 days without repository activity, so re-enable it after a long quiet period.
- [x] **Restore the Supabase project** `dqfdjtrcxobhwdnxmorh`. Done on 2026-12-27: the live API reads from it again.
- [x] **Reinstall Upstash Redis and redeploy.** Done on 2026-12-27: free plan, Frankfurt, database `credit-simulator-ratelimit`.

### Move to Neon

The site leaves Supabase for Neon. All the code is on the branch `neon-migration`; what is left is configuration. **Never write any of these values in the repository, an issue or a chat:** the repository is public.

**A. Prepare**

- [x] Neon project created (Frankfurt, Postgres 18), GitHub secret `DATABASE_URL_DIRECT` set, tables created.
- [ ] **Create a Brevo account** (free plan: 300 emails a day). It sends the site's emails as `no-reply@` your domain, so no new mailbox is needed. First check in its data processing agreement that the data stays in the EU.
- [ ] **Brevo → Senders & domains:** add your domain, and copy the DNS records that Brevo shows to the company that manages the domain. Leave the MX records alone: they deliver your current email. If an SPF or DMARC record already exists, merge the two rather than add a second one. Then add the sender `no-reply@` your domain.
- [ ] **Brevo → SMTP & API → SMTP:** create an SMTP key (not an API key). Leave the restriction to authorized IP addresses off for SMTP keys: Vercel's addresses change.
- [ ] **Brevo:** turn click tracking off for transactional emails if the account offers it. It can rewrite the sign-in links.

**B. Test on a preview**

- [ ] **Neon:** create a branch named `dev` from the main one. Do it before production has users: a branch copies the data.
- [ ] **Create two passwords.** Run this once for each, in PowerShell. They have no special character, so they can go in a connection string as they are.

  ```powershell
  [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
  ```

- [ ] **Neon → SQL Editor, branch `dev`:** set them.

  ```sql
  alter role credit_api with login password 'FIRST_PASSWORD';
  alter role credit_web with login password 'SECOND_PASSWORD';
  ```

- [ ] **Vercel → Settings → Environment Variables:** add these for **Preview** only, limited to the branch `neon-migration`.

  | Name | Value |
  |---|---|
  | `DATABASE_URL` | Neon → Connect, branch `dev`, connection pooling **on**. Replace the user with `credit_api` and the password with the first one. |
  | `DATABASE_URL_WEB` | The same string, with `credit_web` and the second password. |
  | `BETTER_AUTH_SECRET` | A third value from the PowerShell command. |
  | `SMTP_HOST` | `smtp-relay.brevo.com` |
  | `SMTP_PORT` | Not needed: the site uses 465 by default, and Brevo accepts it. |
  | `SMTP_USER` | The login shown on Brevo's SMTP page. It may differ from your account email. |
  | `SMTP_PASSWORD` | The SMTP key. |
  | `EMAIL_FROM` | `Credit Simulator <no-reply@example.com>`, with the sender added in Brevo. |
  | `CRON_SECRET` | A fourth value from the PowerShell command. |

- [ ] **Deploy `neon-migration` again**, because Vercel applies variables to new deployments only. Then test on the preview: sign in from the email (its link must point to the preview, not to Brevo), run a simulation, find it in the history, share it, sign out.

**C. Switch production** (the order and the details are in phase 5 of [`docs/neon-migration-plan.md`](docs/neon-migration-plan.md))

- [ ] **Neon → SQL Editor, main branch:** set two **new** passwords for `credit_api` and `credit_web`, as in B.
- [ ] **Vercel:** add the same variables for **Production**, with the strings of the main branch, a new `BETTER_AUTH_SECRET` and a new `CRON_SECRET`. Keep the `SUPABASE_*` ones: going back needs them.
- [ ] **GitHub → Settings → Secrets and variables → Actions:** add the secret `CRON_SECRET`, with the value given to production.
- [ ] **Move the data**, then merge `neon-migration` into `main`. Everyone has to sign in again.
- [ ] **GitHub → Actions → Rate alerts:** run it by hand and check that it succeeds.

**D. After two weeks without a problem**

- [ ] Delete the `SUPABASE_*` and `NEXT_PUBLIC_SUPABASE_*` variables in Vercel, and the `SUPABASE_*` secrets in GitHub.
- [ ] Delete the Supabase project. **This cannot be undone.**

### Checks on the live site

- [ ] **History:** sign in, run a simulation from the form, and check that it appears in `/history`.
- [ ] **Share links:** share that simulation, reload `/history`, and check that the link and its Revoke button are still there.
- [ ] **Dependabot:** on the next patch or minor pull request, check that the auto-merge workflow runs and that GitHub accepts the merge.

### Decisions

- [x] **Euro rate series.** Now the ECB series for loans fixed for more than 10 years (code `P`), instead of one year or less (`F`).
- [x] **UK rate series.** Now `IUMBV42`, new 5-year fixed-rate loans at 75% loan-to-value, instead of the revert-to-rate `IUMTLMV`.
- [x] **What the API should do when Redis is unreachable.** It answers 503. See [`docs/rate-limiting.md`](docs/rate-limiting.md).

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

---

## Global Code Review Backlog (December 2026 — Pass 2)

Tracked follow-up items from the deep-dive global review across `src/credit_simulator/`, `api/`, `supabase/functions/`, and `web/`.

### Bugs & Code Improvements

- [x] **(P0) Fix Sweet-Spot table `NaN` on `/results` and type `SimulateResponse.sweet_spot`** — [`web/app/results/page.tsx`](web/app/results/page.tsx), [`web/lib/api.ts`](web/lib/api.ts), [`api/models.py`](api/models.py)
  - Add typed `SweetSpotMilestoneResponse`, `TierEconomicsResponse`, and `SweetSpotAnalysisResponse` to `api/models.py`; align `SweetSpotMilestone`/`SweetSpotAnalysis` in `web/lib/api.ts`; read `m.plan.monthly_installment`, `m.plan.total_cost_of_credit`, `m.effective_rate`, and computed savings vs. previous milestone on `/results`.
- [x] **(P1) Fix `SimulatorForm` live-rate override and `best` profile prefill** — [`web/components/SimulatorForm.tsx`](web/components/SimulatorForm.tsx)
  - Send the refreshed live rate in `POST /api/simulate` even when "Customize profile" stays collapsed, and prefill overrides using `annual_rate_best`/`insurance_rate_best` when `profile_quality === 'best'`.
- [x] **(P1) Fix France `PurchaseTaxPanel` breakdown (8.50% → 7.50%) and respect `purchase_taxes` overrides** — [`web/components/PurchaseTaxPanel.tsx`](web/components/PurchaseTaxPanel.tsx), [`web/lib/calculators.ts`](web/lib/calculators.ts)
  - Align FR indicative components with `src/credit_simulator/profiles.py` (`0.075`) and reconcile the displayed total with `result.purchase_taxes` when overridden.
- [x] **(P1) Normalize ISO currency codes (`EUR`/`GBP`/`USD`) in shared currency formatter** — [`web/lib/calculators.ts`](web/lib/calculators.ts), [`web/app/results/page.tsx`](web/app/results/page.tsx), [`web/app/share/[token]/page.tsx`](web/app/share/%5Btoken%5D/page.tsx), [`web/app/compare/page.tsx`](web/app/compare/page.tsx), [`web/components/SweetSpotHeatmap.tsx`](web/components/SweetSpotHeatmap.tsx), [`web/components/WhatIfPanel.tsx`](web/components/WhatIfPanel.tsx)
  - Map `EUR`/`GBP`/`USD` to `€`/`£`/`$` (or spaced `EUR 1,407.70` when code mode is chosen) instead of rendering `EUR1,407.70`.
- [ ] **(P1) Fix `/rates` live-source labeling and numeric column sorting** — [`web/app/rates/page.tsx`](web/app/rates/page.tsx)
  - Do not mislabel live-scraped countries without a static `last_updated_date` as `"No live source"`, disable Refresh on unsupported countries, and sort rate columns numerically instead of lexicographically.
- [ ] **(P1) Fix `WhatIfPanel` async race condition and max duration cap** — [`web/components/WhatIfPanel.tsx`](web/components/WhatIfPanel.tsx)
  - Guard debounced `simulate()` calls against out-of-order responses and lift the hardcoded `max="360"` cap so GB (`420` mo) and valid API durations up to `600` mo work.
- [ ] **(P1) Align `analyze_sweet_spot` duration with `optimize()` result** — [`src/credit_simulator/optimizer.py`](src/credit_simulator/optimizer.py)
  - Evaluate sweet-spot milestones at the chosen loan duration when duration is not pinned by the user, instead of hardcoding `240` months.
- [ ] **(P2) Validate CLI `rates set` bounds and `SessionProfileStore` setters** — [`src/credit_simulator/profiles.py`](src/credit_simulator/profiles.py), [`src/credit_simulator/rate_cli.py`](src/credit_simulator/rate_cli.py)
  - Reject negative rates or percentage-typed values (`>= 1`) before storing overrides.
- [ ] **(P2) Fix minor Python financial precision edge cases** — [`src/credit_simulator/resolver.py`](src/credit_simulator/resolver.py), [`src/credit_simulator/profiles.py`](src/credit_simulator/profiles.py), [`src/credit_simulator/optimizer.py`](src/credit_simulator/optimizer.py)
  - Quantize `min_down_payment` to `0.01`, clamp `CountryProfile.rate_for_ltv` at `>= 0`, and keep `marginal_saving_per_1k` within a single LTV tier.

### Security & Reliability

- [ ] **(P1) Add `withAuthTimeout` and user-visible error handling in `/alerts`** — [`web/app/alerts/page.tsx`](web/app/alerts/page.tsx)
  - Guard `supabase.auth.getSession()` with `withAuthTimeout` and surface `listAlerts`/`deleteAlert` failures instead of swallowing errors silently.
- [ ] **(P2) Harden CSV export against formula injection and unsanitized filenames** — [`web/app/results/page.tsx`](web/app/results/page.tsx)
  - Neutralize leading `=`, `+`, `-`, `@` in `csvField()` and sanitize the `currency` token in `amortization_*.csv`.
- [ ] **(P2) Harden auth error hygiene and post-login `next` redirect** — [`web/app/auth/page.tsx`](web/app/auth/page.tsx), [`web/app/auth/callback/route.ts`](web/app/auth/callback/route.ts)
  - Map Supabase auth errors to friendly localized messages, add a resend cooldown, and support validated same-origin `next` redirects in `/auth/callback`.
- [ ] **(P2) Restrict `~/.credit_simulator` directory and file permissions on Unix** — [`src/credit_simulator/preferences.py`](src/credit_simulator/preferences.py)
  - Create `~/.credit_simulator` with mode `0o700` and `preferences.json` with `0o600` since it stores income and savings.

### Feature Gaps

- [x] **Wire `/preferences` into `/simulate` and `/results`** — [`web/app/preferences/page.tsx`](web/app/preferences/page.tsx), [`web/components/SimulatorForm.tsx`](web/components/SimulatorForm.tsx), [`web/app/results/page.tsx`](web/app/results/page.tsx)
  - Load `default_country`, `default_optimization_preference`, and `currency_display` for signed-in users so saved preferences take effect.
- [ ] **Resolve Belgium (`BE`) rate alert dead end** — [`web/app/alerts/page.tsx`](web/app/alerts/page.tsx), [`src/credit_simulator/fetcher.py`](src/credit_simulator/fetcher.py), [`supabase/functions/rate-alerts/index.ts`](supabase/functions/rate-alerts/index.ts)
  - Add an ECB MIR live rate source for `BE` (matching `DE`/`FR`/`ES`/`IT`/`NL`) or disable unsupported countries in `/alerts`.
- [x] **Expose missing `SimulateRequest` inputs in `SimulatorForm`** — [`web/components/SimulatorForm.tsx`](web/components/SimulatorForm.tsx)
  - Add optional advanced inputs for `purchase_taxes`, `fixed_loan_duration_months`, `max_monthly_payment`, `preferred_down_payment`, and `opportunity_cost_rate`.
- [x] **Surface computed financial insights on `/results`** — [`web/app/results/page.tsx`](web/app/results/page.tsx)
  - Display APR (`effective_annual_rate`), LTV, DTI, marginal saving per 1k, effective annual yield, rate-floor down payment, `tier_economics`, and milestone badges (`is_sweet_spot`, `is_rate_floor`, `is_user_choice`).
- [x] **Add sign-out controls and print/PDF export on `/results`** — [`web/components/SignOutButton.tsx`](web/components/SignOutButton.tsx), [`web/app/results/page.tsx`](web/app/results/page.tsx), [`web/app/globals.css`](web/app/globals.css)
  - Added SignOutButton on `/` and `/preferences`, and a Print / PDF button with `@media print` styles on `/results`.
- [ ] **Add direct Share action from `/results`** — [`web/app/results/page.tsx`](web/app/results/page.tsx), [`api/routes/simulate.py`](api/routes/simulate.py)
  - Return the persisted simulation `id` from `POST /api/simulate` when signed in so `/results` can create/copy a share link directly without navigating to `/history`.
