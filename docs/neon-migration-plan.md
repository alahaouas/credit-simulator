# Technical Plan: Migrate `credit-simulator` from Supabase to Neon

Status: proposed · 2026-12-27 · Not started

## 1. Objectives & Constraints

| Goal / Constraint | Detail |
|---|---|
| **Why** | Supabase's free plan caps active projects per owner and pauses projects after ~7 days of inactivity (requiring a keep-alive workflow). Neon's free plan allows up to 100 projects, scales compute to zero without disabling the project, and matches the repo's minimal database/auth footprint. |
| **Target monthly cost** | **$0/month** — Neon Free (100 projects, 100 CU-hours/project/month, 1 GB storage, 10 branches, scale-to-zero after 5 min) + Vercel Hobby (existing `web` + `api` Services) + Upstash Redis Free (existing) + Resend Free (transactional emails). Re-verify current provider limits before starting. |
| **Zero data loss** | Preserve existing production user data (`simulations`, `user_preferences`, `api_keys`, `rate_alerts`) and existing `csim_*` API keys. |
| **No API contract breakage** | All `/api/*` paths, JSON payloads, HTTP status codes (including 401 vs 503 fail-closed auth semantics), and OpenAPI schemas stay unchanged. |
| **Keep CI gates green on every PR** | `ruff`, `pytest` (≥ 90% branch coverage on `src/` + `api/`), `pip-audit`, `npm audit --audit-level=high` (dev-inclusive, 0 baseline), `npm run typecheck` (TypeScript 7 native) + `next build` (TS 6), `npm run check:routes`, `test_ts_openapi_contract.py`, and Playwright E2E. |
| **Reversible until final decommission** | Keep the Supabase project paused (not deleted) for 2 weeks post-cut-over as the rollback path. |

---

## 2. Current Supabase Footprint (Audited 2026-12-27)

| Area | Files | What Supabase Does Today |
|---|---|---|
| **Database schema** | `supabase/migrations/001`–`010` | 4 tables (`simulations`, `user_preferences`, `api_keys`, `rate_alerts`), FKs to `auth.users(id)`, `CHECK` constraint (`007`), share-token partial unique index (`005`) & expiry (`008`), `user_id` indexes (`009`), Postgres RPC `get_user_simulation_stats` (`010`), RLS policies (`auth.uid() = user_id`), PostgREST grants. |
| **API DB client** | [`api/db.py`](../api/db.py) | Singleton `supabase-py` client using `SUPABASE_SERVICE_ROLE_KEY` (bypasses RLS). |
| **API data access** | [`api/auth.py`](../api/auth.py), [`api/routes/simulate.py`](../api/routes/simulate.py), [`api/routes/history.py`](../api/routes/history.py), [`api/routes/share.py`](../api/routes/share.py), [`api/routes/preferences.py`](../api/routes/preferences.py), [`api/routes/api_keys.py`](../api/routes/api_keys.py), [`api/routes/alerts.py`](../api/routes/alerts.py) | **23** `db.table(...)` calls + **1** `db.rpc("get_user_simulation_stats")` call. All ownership scoping is enforced in SQL predicates (`user_id = ...`). |
| **API auth** | [`api/auth.py`](../api/auth.py) | Bearer JWT verified per-request via network call `db.auth.get_user(token)` (400/401/403/404 → anonymous; 429/500/unreachable → 503). API keys (`csim_<64 hex>`) verified via PBKDF2-HMAC-SHA256 (600k iter) against `api_keys`. |
| **Web auth & middleware** | [`web/lib/supabase.ts`](../web/lib/supabase.ts), [`web/lib/supabase-server.ts`](../web/lib/supabase-server.ts), [`web/middleware.ts`](../web/middleware.ts), [`web/app/auth/callback/route.ts`](../web/app/auth/callback/route.ts), [`web/app/auth/page.tsx`](../web/app/auth/page.tsx), [`web/components/SignOutButton.tsx`](../web/components/SignOutButton.tsx) | Magic link (`signInWithOtp` with 15s timeout + 1 retry + 30s resend cooldown), PKCE callback with `safeRedirectPath`, Node.js runtime middleware session refresh on 5 private route prefixes, local sign-out. |
| **Web session consumers** | `web/app/{page,alerts,compare,history,preferences,settings}/page.tsx`, [`web/components/SimulatorForm.tsx`](../web/components/SimulatorForm.tsx), [`web/hooks/useShareToken.ts`](../web/hooks/useShareToken.ts), [`web/lib/userPreferences.ts`](../web/lib/userPreferences.ts) | Read `session.access_token` and pass `Authorization: Bearer <jwt>` to `/api/*` via [`web/lib/api.ts`](../web/lib/api.ts). Browser never queries Postgres directly. |
| **CSP & bundling** | [`web/next.config.mjs`](../web/next.config.mjs) | Adds `NEXT_PUBLIC_SUPABASE_URL` origin to `connect-src`; lists `@supabase/*` in `optimizePackageImports`. |
| **Daily rate alerts** | [`supabase/functions/rate-alerts/index.ts`](../supabase/functions/rate-alerts/index.ts), [`handler.ts`](../supabase/functions/rate-alerts/handler.ts), [`logic.ts`](../supabase/functions/rate-alerts/logic.ts) | Deno Edge Function triggered by `pg_cron`, guarded by `x-cron-secret`. Duplicates ECB/BoE/FRED fetchers from Python `fetcher.py`; resolves emails via `auth.admin.getUserById`; sends via Resend; enforces 7-day cooldown. |
| **CI / Ops** | [`.github/workflows/ci.yml`](../.github/workflows/ci.yml), [`deploy-supabase.yml`](../.github/workflows/deploy-supabase.yml), [`supabase-keepalive.yml`](../.github/workflows/supabase-keepalive.yml) | CI injects placeholder `NEXT_PUBLIC_SUPABASE_*` env vars and runs Deno handler unit tests under `node --test`. Keep-alive is unnecessary on Neon because scale-to-zero does not pause/disable projects. |
| **Tests** | [`tests/api/conftest.py`](../tests/api/conftest.py) + 8 API test files; [`web/e2e/fixtures.ts`](../web/e2e/fixtures.ts) + 7 Playwright specs | API tests mock the `supabase-py` fluent chain with `MagicMock`. [`test_ts_openapi_contract.py`](../tests/api/test_ts_openapi_contract.py) asserts `ECB_COUNTRIES` in `rate-alerts/index.ts`. E2E injects `sb-*-auth-token` cookies and intercepts `**/auth/v1/**`. |

---

## 3. Target Architecture

```mermaid
flowchart LR
    Browser["Browser"] -->|"/* and /api/auth/*"| Web["Vercel Service: web (Next.js 15)"]
    Browser -->|"/api/* (Bearer JWT / X-Api-Key)"| Api["Vercel Service: api (FastAPI)"]
    Web -->|"Auth proxy (Neon Auth / Better Auth)"| Auth["Neon Auth (Managed Better Auth)"]
    Web -.->|"Magic link email"| Resend["Resend"]
    Auth -->|"neon_auth schema"| Neon[("Neon Postgres — eu-central-1")]
    Api -->|"psycopg 3 via PgBouncer (-pooler)"| Neon
    Api -->|"PyJWT + cached JWKS"| Auth
    Api -->|"Rate-limit buckets"| Redis[("Upstash Redis — Frankfurt")]
    GHA["GitHub Actions (daily 09:00 UTC)"] -->|"POST /api/internal/rate-alerts/run (x-cron-secret)"| Api
    Api -.->|"Rate alert email"| Resend
```

### Key Architectural Decisions

#### 3.1 Auth Strategy: Neon Auth (Primary) vs Self-Hosted Better Auth (Fallback)

| Criterion | Option A: **Neon Auth** (Managed Better Auth) — *Recommended* | Option B: Self-Hosted **Better Auth** in `web/` |
|---|---|---|
| **Cost** | $0/month (included on Neon Free, supports Magic Links + JWKS). | $0/month. |
| **Next.js DB driver** | None — `@neondatabase/auth` proxies to `NEON_AUTH_BASE_URL` over HTTPS. | Must add `pg` or `@neondatabase/serverless` + `DATABASE_URL` secret to `web/`. |
| **JWKS on Preview deploys** | Hosted on `*.neon.tech` — reachable from FastAPI even when Vercel Standard Protection guards Preview URLs. | Hosted on Next.js `/api/auth/jwks` — blocked by Vercel Auth on Preview deploys unless FastAPI reads the `jwks` table directly from Postgres. |
| **Neon branching** | Auth state (`neon_auth` schema) clones automatically with `dev` / preview branches. | Requires applying Better Auth tables via migrations on each branch. |
| **Magic-link email** | Built-in mailer out of the box, or `send.magic_link` webhook → Resend. | Direct Resend `fetch()` inside `sendMagicLink` callback. |
| **User UUID preservation** | Neon Auth generates new user IDs on first sign-in → one-time SQL `UPDATE` remaps `user_id` across 4 tables (trivial for 1 production user). | Can insert the production user with the exact Supabase UUID. |
| **FastAPI verification** | **Identical in both options:** `PyJWT[crypto]` + `PyJWKClient` against `AUTH_JWKS_URL`. | Same (or direct `jwks` table query). |

> [!IMPORTANT]
> **Phase 0 Gate (30-minute spike):** Before writing migration PRs, verify in a throwaway branch that `@neondatabase/auth`:
> 1. Passes `npm audit --audit-level=high` (0 high/critical advisories) and `npm run typecheck` (TS 7 native) + `next build` (TS 6).
> 2. Issues Magic Links cleanly and exposes `/.well-known/jwks.json` verifiable by `PyJWT[crypto]` (`EdDSA` / `RS256`).
> 3. Confirm the exact column type of `neon_auth."user".id` (`uuid` vs `text`) so FK constraints in `db/migrations/` match.
>
> If any of (1)–(3) fails, switch cleanly to **Option B (Self-Hosted Better Auth)** — Phases 1, 2, 4, 5, and FastAPI JWT verification do not change.

#### 3.2 Vercel Services Routing (`/api/auth/*` Carve-Out)

Today [`vercel.json`](../vercel.json) sends **every** `/api/(.*)` request to `services.api` (FastAPI). Because the Next.js auth route handler lives at `web/app/api/auth/[...path]/route.ts`, **route ordering must be updated explicitly**:

```json
"rewrites": [
  { "source": "/api/auth/(.*)", "destination": { "service": "web" } },
  { "source": "/api/(.*)", "destination": { "service": "api" } },
  { "source": "/(.*)", "destination": { "service": "web" } }
]
```

And in [`web/next.config.mjs`](../web/next.config.mjs) (for local `npm run dev`), exclude `/api/auth/` from the FastAPI proxy rewrite:

```js
{ source: '/api/:path((?!auth(?:/|$)).*)', destination: `${BACKEND_URL}/api/:path*` }
```

- **CSP tightening:** Because browser auth calls stay same-origin (`/api/auth/*`), `connect-src` in [`web/next.config.mjs`](../web/next.config.mjs) tightens to `'self'` only (no third-party auth origin exposed in the client bundle).
- **SEO guard:** `app/api/auth/[...path]/route.ts` has no `page.tsx`, so `npm run check:routes` stays green without changes to `lib/site.ts`.

#### 3.3 Serverless Postgres Connection Strategy (Vercel FastAPI → Neon)

On **Vercel serverless Python functions**, holding idle in-process pools across ephemeral instances risks stale sockets after Neon's 5-minute scale-to-zero suspend.

- **Dependency:** `psycopg[binary]>=3.2` (no `psycopg_pool` background threads needed; verify Linux wheel + `pip-audit`).
- **Runtime URL (`DATABASE_URL`):** Use Neon's **PgBouncer pooled endpoint** (`-pooler` host, `sslmode=require`, `connect_timeout=10`).
- **Prepared statements disabled:** Pass `prepare_threshold=None` to `psycopg.connect(...)` — required for PgBouncer transaction pooling.
- **Connection lifecycle:** FastAPI `get_db()` opens a connection per request via a context manager with one retry on transient `OperationalError` for Neon scale-to-zero wakeups.
- **Migrations URL (`DATABASE_URL_DIRECT`):** Use Neon's **direct (unpooled)** endpoint so DDL/transactional migrations do not go through PgBouncer.

#### 3.4 Data Access Layer (`api/repo.py`) & Serialization Invariants

Replace all 23 `db.table(...)` + 1 `db.rpc(...)` calls with a dedicated repository module (`api/repo.py`) using parameterized SQL (`%s` placeholders):

- **Type normalization at the repo boundary:** `psycopg` returns `uuid.UUID` and `datetime.datetime`, whereas `supabase-py` (PostgREST JSON) returned `str`. `api/repo.py` must convert `UUID → str(v)` and `datetime → v.isoformat()` so every route and Pydantic response model keeps its exact contract.
- **Invalid UUID handling:** Querying a Postgres `uuid` column with a malformed string (e.g. `GET /api/simulations/not-a-uuid`) raises `InvalidTextRepresentation`. Validate UUID syntax in `api/repo.py` (or return `None` / `False`) so routes continue returning **404**, matching existing behavior.
- **Stats aggregation (`010_simulation_stats_rpc.sql`):** Move the exact SQL from `010_simulation_stats_rpc.sql` directly into `repo.get_user_simulation_stats(user_id)` as a single parameterized query. This removes the RPC-plus-Python-fallback dual path in [`api/routes/history.py`](../api/routes/history.py) while preserving exact Postgres `numeric` arithmetic.
- **Search query hardening:** Replace PostgREST's `.or_(f"name.ilike.%{safe_like}%,tags.cs.{{{safe}}}")` with clean parameterized SQL:
  `(name ILIKE %s ESCAPE '\' OR tags @> ARRAY[%s]::text[])`
- **Preferences `updated_at`:** `INSERT INTO user_preferences ... ON CONFLICT (user_id) DO UPDATE SET ..., updated_at = now()`.
- **Counts:** Replace `SELECT id` + `len()` in `alerts.py` and `api_keys.py` with `SELECT count(*)`.
- **RLS:** Dropped. Neon is only ever accessed by the FastAPI backend using its database role; all queries explicitly filter by `user_id = %s`.

#### 3.5 FastAPI Authentication (`api/auth.py`)

Keep the exact `optional_user` / `require_user` signatures and fail-closed semantics:

| Input / Condition | Behavior |
|---|---|
| No `Authorization` / `X-Api-Key` | Returns `None` (`require_user` → 401). |
| `Bearer <jwt>`, `AUTH_JWKS_URL` unset | Raises **503** (`Authentication service not configured`). |
| `Bearer <jwt>`, expired / bad signature / bad `iss` or `aud` / missing `sub` | Returns `None` (`require_user` → 401; `/api/simulate` → anonymous 200 without saving). |
| `Bearer <jwt>`, JWKS fetch error / timeout / unreachable (`PyJWKClientConnectionError` / network error) | Raises **503** (`Authentication service error`) — preserves fail-closed rule. |
| `X-Api-Key` malformed | Fast-rejected before PBKDF2 → `None` (401). |
| `X-Api-Key` valid format | `limit_api_key_attempts(request)` → PBKDF2-HMAC-SHA256 → `repo.find_api_key_by_hash(key_hash)` → best-effort `touch_api_key_last_used`. DB error → **503**. |

- **Dependency:** `PyJWT[crypto]>=2.10` (`cryptography` supports both `EdDSA`/Ed25519 and `RS256`).
- **Caching:** `PyJWKClient(jwks_url, cache_keys=True, lifespan=3600, timeout=5)` initialized lazily (`@lru_cache`), so warm serverless instances verify JWTs in <1 ms with zero network I/O.

#### 3.6 Rate Alerts Job (Replacing Supabase Edge Function + `pg_cron`)

- **New modules:**
  - `api/jobs/rate_alerts.py` — ports [`handler.ts`](../supabase/functions/rate-alerts/handler.ts) + [`logic.ts`](../supabase/functions/rate-alerts/logic.ts) to Python using `Decimal` (no micro-unit integer workaround needed) and **reuses `credit_simulator.fetcher.fetch_rate` directly** (eliminating duplicated ECB/BoE/FRED fetchers).
  - Joins `rate_alerts` with the auth users table (`neon_auth."user"` or `public."user"`) in a single query (`repo.list_active_rate_alerts_with_email()`), replacing the N+1 `auth.admin.getUserById` calls.
  - Sends emails via Resend (`requests.post("https://api.resend.com/emails", timeout=10)`).
- **Internal endpoint:** `POST /api/internal/rate-alerts/run` (`include_in_schema=False` so it stays out of `/api/docs` and `test_ts_openapi_contract.py`), guarded by `hmac.compare_digest(x_cron_secret, CRON_SECRET)` (fail-closed 401/503).
- **Scheduler:** `.github/workflows/rate-alerts.yml` running daily at `0 9 * * *` UTC + `workflow_dispatch`, calling `curl --fail-with-body --retry 2 --retry-delay 5 --max-time 60 -X POST -H "x-cron-secret: $CRON_SECRET" "$SITE_URL/api/internal/rate-alerts/run"`.
  - *Note:* GitHub disables scheduled workflows after 60 days of zero repo commits (same caveat as `supabase-keepalive.yml`). If desired later, evaluate Vercel Cron (`GET` endpoint) if supported on Vercel Services.

---

## 4. Phased Implementation Plan (PR-by-PR)

Each phase is a self-contained PR. Supabase stays active/paused (untouched) until Phase 6.

### Phase 0 — Neon Provisioning & Auth Spike (0.5 day, no code merged)
1. Create Neon project `credit-simulator` in **AWS `eu-central-1` (Frankfurt)** (co-located with Vercel functions and Upstash Redis), with branches `main` (prod) and `dev` (local + CI).
2. Enable Neon Auth on `credit-simulator` and run the 30-minute spike:
   - Verify `@neondatabase/auth` passes `npm audit --audit-level=high`, `npm run typecheck` (TS 7), and `next build` (TS 6).
   - Verify Magic Link flow + Resend email delivery (built-in vs webhook) + `/.well-known/jwks.json` verification with `PyJWT[crypto]`.
   - Record the exact `neon_auth."user"` schema (`id` column type: `uuid` vs `text`, `email` column name).
3. Lock decision: **Option A (Neon Auth)** or **Option B (Self-Hosted Better Auth)**.

### Phase 1 — Schema, Migration Runner & Neon CI Setup (PR 1 — 0.5 day)
- Create `db/migrations/001_initial_schema.sql` translating `supabase/migrations/001`–`009`:
  - `simulations` (with `name`, `tags`, `share_token`, `share_token_expires_at`, partial unique index, `user_id` index)
  - `user_preferences` (PK `user_id`)
  - `api_keys` (unique `key_hash`, `user_id` index)
  - `rate_alerts` (`CHECK` constraint `rate_alerts_target_rate_valid`, `user_id` index)
  - Drop RLS policies, `auth.users` FK, and Supabase role grants. (Add FK to `neon_auth."user"(id)` or `public."user"(id)` once auth tables exist.)
- Add `scripts/migrate.py` (~50 lines, `psycopg`, tracks applied files in `schema_migrations`, runs against `DATABASE_URL_DIRECT`, idempotent).
- Add `.github/workflows/deploy-neon.yml` (modeled on `deploy-supabase.yml` with `workflow_run` on CI + `ref: main` + `workflow_dispatch`).
- Add `docs/neon-setup.md`.
- **Acceptance criteria:** `python scripts/migrate.py` succeeds twice in a row (idempotent) on Neon `dev` branch; all tables, constraints, and indexes exist.

### Phase 2 — FastAPI Repository & `psycopg` Data Layer (PR 2 — 1 to 1.5 days)
- Update [`pyproject.toml`](../pyproject.toml): add `psycopg[binary]>=3.2` (keep `supabase` temporarily until Phase 3 switches Bearer verification).
- Update [`api/db.py`](../api/db.py) to read `DATABASE_URL`, manage `psycopg` connections (`prepare_threshold=None`, `connect_timeout=10`, 1 connect retry on transient cold-start error), and provide `get_repo` / `require_repo`.
- Create `api/repo.py` implementing all 22 repository methods with UUID/ISO-datetime normalization and invalid-UUID → `None` guards.
- Refactor all 6 route modules (`alerts`, `api_keys`, `history`, `preferences`, `share`, `simulate`) + `api/auth.py` (API-key path only) to call `repo.*`.
- Rewrite [`tests/api/conftest.py`](../tests/api/conftest.py) and API unit tests to use a lightweight `FakeRepo` (replacing fragile `MagicMock` chains) + add unit tests for `api/repo.py` and `api/db.py`.
- Add optional integration test marker (`@pytest.mark.neon`) runnable locally / in CI against Neon `dev` branch (`DATABASE_URL`).
- **Acceptance criteria:** `pytest` passes with ≥ 90% branch coverage; `ruff` and `pip-audit` pass; OpenAPI contract tests unchanged and green.

### Phase 3 — Auth Migration (Web + FastAPI JWT Verification) (PR 3 — 1.5 to 2 days)
- **FastAPI (`api/auth.py`):**
  - Add `PyJWT[crypto]>=2.10` to [`pyproject.toml`](../pyproject.toml); remove `supabase`.
  - Replace `db.auth.get_user(token)` with `PyJWKClient(AUTH_JWKS_URL)` + `jwt.decode(..., algorithms=["EdDSA", "RS256"], issuer=..., audience=...)` validating `sub` and `exp`.
  - Update [`tests/api/test_auth.py`](../tests/api/test_auth.py) to test real signed EdDSA/RS256 tokens (valid, expired, wrong signature, missing `AUTH_JWKS_URL` → 503, unreachable JWKS → 503).
- **Routing & Config:**
  - Update [`vercel.json`](../vercel.json) to route `/api/auth/(.*)` → `services.web` before `/api/(.*)` → `services.api`.
  - Update [`web/next.config.mjs`](../web/next.config.mjs): exclude `/api/auth` from dev rewrite, tighten CSP `connect-src` to `'self'`, remove `@supabase/*` from `optimizePackageImports`.
- **Web Auth Implementation:**
  - Install `@neondatabase/auth` (or `better-auth` + DB driver if Option B); remove `@supabase/ssr` & `@supabase/supabase-js`; regenerate [`web/THIRD-PARTY-NOTICES.md`](../web/THIRD-PARTY-NOTICES.md).
  - Replace `web/lib/supabase.ts` & `web/lib/supabase-server.ts` with `web/lib/auth.ts` & `web/lib/auth-server.ts`, preserving:
    - `withAuthTimeout` (15s timeout) + single retry on transient failure in `signInWithMagicLink`
    - `getOptionalAccessToken()` (5s timeout, fail-open to `undefined` for public pages)
    - `getAccessToken()` (returns JWT for Bearer header)
    - `signOut()`
  - Add `web/app/api/auth/[...path]/route.ts`.
  - Update `web/app/auth/page.tsx` and `web/app/auth/callback/route.ts` (preserve `safeRedirectPath`, 30s resend cooldown, localized errors).
  - Update [`web/middleware.ts`](../web/middleware.ts) (keep `runtime: 'nodejs'`).
  - Migrate all 9 web call sites (`page`, `alerts`, `compare`, `history`, `preferences`, `settings`, `SignOutButton`, `SimulatorForm`, `useShareToken`, `userPreferences`).
- **Tests & CI:**
  - Update [`web/e2e/fixtures.ts`](../web/e2e/fixtures.ts) and Playwright specs (`auth`, `alerts`, `compare`, `history`, `preferences`, `settings`, `simulate`) to mock `/api/auth/**` instead of `sb-*-auth-token` + `**/auth/v1/**`.
  - Update [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) placeholder env vars (`NEON_AUTH_BASE_URL`, `NEON_AUTH_COOKIE_SECRET`).
- **Acceptance criteria:** Full preview deployment on Vercel passes end-to-end magic-link sign-in, session persistence, sign-out, and Bearer-authenticated API calls; all 4 CI jobs (`changes`, `python`, `web`, `e2e`) are green.

### Phase 4 — Rate Alerts Job Migration (PR 4 — 0.5 to 1 day)
- Implement `api/jobs/rate_alerts.py` + `POST /api/internal/rate-alerts/run` (`include_in_schema=False`), reusing `credit_simulator.fetcher.fetch_rate`.
- Add comprehensive unit tests (`tests/api/test_rate_alerts_job.py`) covering:
  - missing/wrong `x-cron-secret` → 401 (fail-closed when `CRON_SECRET` unset)
  - 7-day cooldown with 1-hour tolerance
  - `Decimal` threshold boundary (`current <= target` triggers; `current > target` skips)
  - missing `RESEND_API_KEY` (skips without updating `last_notified_at`)
  - per-alert failure isolation (one failing email does not abort remaining alerts)
  - DB / fetcher errors
- Add `.github/workflows/rate-alerts.yml` (daily `0 9 * * *` + `workflow_dispatch`).
- Remove the `supabase/functions/rate-alerts` check from [`tests/api/test_ts_openapi_contract.py`](../tests/api/test_ts_openapi_contract.py) and the Deno unit test step from [`.github/workflows/ci.yml`](../.github/workflows/ci.yml).
- **Acceptance criteria:** `pytest` ≥ 90% branch coverage; manual trigger against Neon `dev` branch sends test email via Resend and updates `last_notified_at`.

### Phase 5 — Production Data Migration & Cut-Over (0.5 day, manual runbook)
1. **Apply schema to Neon `main`:** Run `python scripts/migrate.py` with production `DATABASE_URL_DIRECT`.
2. **Export Supabase data:** From the active Supabase project `dqfdjtrcxobhwdnxmorh`, export public tables (`simulations`, `user_preferences`, `api_keys`, `rate_alerts`) as data-only SQL/CSV plus the production user's `(id, email)` from `auth.users`.
3. **Provision production user in Neon:**
   - *Option A (Neon Auth):* Sign in once on the new Neon Auth preview/prod URL with the production email → capture `new_user_id` from `neon_auth."user"`. Import data, then run a single transaction remapping `user_id = old_uuid` → `new_user_id` across all 4 tables, and add the FK constraints.
   - *Option B (Better Auth):* Insert the user directly with `old_uuid` + email, then import all 4 tables with FKs intact.
4. **Verify row counts & integrity:** Compare `COUNT(*)` per table between Supabase and Neon; verify JSONB payloads and `key_hash` values match verbatim.
5. **Switch Vercel production env vars & redeploy:**
   - Remove: `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`.
   - Add (API): `DATABASE_URL` (pooled), `AUTH_JWKS_URL`, `AUTH_ISSUER` / `AUTH_AUDIENCE` (if required), `CRON_SECRET`, `RESEND_API_KEY`, `RESEND_FROM`, `FRED_API_KEY`.
   - Add (Web): `NEON_AUTH_BASE_URL`, `NEON_AUTH_COOKIE_SECRET` (or `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL`, `DATABASE_URL`, `RESEND_API_KEY` for Option B).
   - Add GitHub Actions secrets: `DATABASE_URL_DIRECT` (for `deploy-neon.yml`), `CRON_SECRET` (for `rate-alerts.yml`).
6. **Production smoke test checklist:**
   - [ ] Magic-link sign-in + `/auth/callback?next=/history` redirect works; check zero browser CSP errors.
   - [ ] Existing history, stats (`/api/simulations/stats`), preferences, share links, and rate alerts load.
   - [ ] Run new simulation → saved to `/history` → create & revoke share link → delete simulation.
   - [ ] Existing `csim_*` API key still authenticates against `GET /api/alerts`.
   - [ ] Sign-out clears session and tab storage.
   - [ ] Trigger `rate-alerts.yml` via `workflow_dispatch` and verify 200 JSON response.

### Phase 6 — Cleanup (PR 5 — 0.5 day, after cut-over is verified)
- Delete `supabase/` directory, `.github/workflows/deploy-supabase.yml`, `.github/workflows/supabase-keepalive.yml`, and [`docs/supabase-setup.md`](supabase-setup.md).
- Update [`CLAUDE.md`](../CLAUDE.md), [`docs/deployment.md`](deployment.md), [`docs/security-headers.md`](security-headers.md), [`docs/api.md`](api.md), [`docs/rate-limiting.md`](rate-limiting.md), [`TODO.md`](../TODO.md), and [`README.md`](../README.md).
- Pause (do not delete) Supabase project `dqfdjtrcxobhwdnxmorh`.

### Phase 7 — Decommission (After 2 Weeks Stable)
- Confirm zero auth/DB/cron errors over 14 days.
- Delete Supabase project `dqfdjtrcxobhwdnxmorh` (irreversible) and remove stale `SUPABASE_*` GitHub Actions secrets.

---

## 5. Risks & Mitigations

| Risk | Severity | Mitigation |
|---|---|---|
| **`/api/auth/*` routed to FastAPI instead of Next.js** | High | Explicitly add `{ "source": "/api/auth/(.*)", "destination": { "service": "web" } }` *before* `/api/(.*)` in `vercel.json` and exclude `/api/auth` in `web/next.config.mjs`. Verify on Preview deploy before cut-over. |
| **`psycopg` prepared statement errors under PgBouncer** | High | Always set `prepare_threshold=None` on runtime connections using Neon's `-pooler` URL; run DDL migrations on the direct unpooled URL (`DATABASE_URL_DIRECT`). |
| **`UUID` / `datetime` type drift vs PostgREST JSON** | Medium | Normalize all `UUID` → `str` and `datetime` → ISO-8601 `str` inside `api/repo.py`; guard malformed UUID path params so routes return 404 instead of 500. |
| **Neon Auth SDK fails `npm audit` or TS 7 native typecheck** | Medium | Gate on Phase 0 30-minute spike; fallback to self-hosted Better Auth cleanly without impacting Phases 1, 2, or 4. |
| **Neon scale-to-zero cold start (~300–800 ms)** | Low | Use `connect_timeout=10` and a single transient connection retry in `api/db.py`; acceptable for low-traffic personal usage. |
| **GitHub Actions disables `rate-alerts.yml` after 60 idle days** | Low | Document in `docs/neon-setup.md` / `TODO.md`; optionally revisit Vercel Cron if Services adds support. |

---

## 6. Rollback Plan (Valid Until Phase 7)

1. Restore the paused Supabase project `dqfdjtrcxobhwdnxmorh` in the Supabase dashboard.
2. Restore `SUPABASE_*` / `NEXT_PUBLIC_SUPABASE_*` env vars in Vercel and redeploy the last pre-cut-over commit on `main`.
3. Re-enable `supabase-keepalive.yml` and `deploy-supabase.yml` if staying on Supabase.
4. Manually copy back any rows created in Neon during the cut-over window (for 1 production user, at most a handful of rows).

---

## 7. Open Decisions

1. **Auth provider choice:** Start with the Phase 0 spike on **Neon Auth (Option A)**, or go straight to **Self-Hosted Better Auth (Option B)**?
2. **Email delivery for magic links:** Use **Neon Auth's built-in mailer** initially or wire **Resend** from day one (Resend is already needed for rate alerts)?
