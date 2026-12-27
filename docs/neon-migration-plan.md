# Technical Plan: Migrate `credit-simulator` from Supabase to Neon

Status: in progress · started 2026-12-27

> [!NOTE]
> **Decisions of 2026-12-27**
> - **Migrate:** yes, to stop depending on a keep-alive job.
> - **Sign-in: Option B, self-hosted Better Auth.** `@neon/auth` 0.10.0 fails the Phase 0 gate: npm refuses to install it next to Next 15.5 (`ERESOLVE`). `better-auth` 1.7.32 installs, adds no advisory, type-checks and builds. A test build completed a magic-link sign-in, sign-out, and a 15-minute EdDSA token that PyJWT verified.
> - **User ids are kept.** Wherever this plan describes Option A (Neon Auth, trusted domains, `user_id_map`, `NEON_AUTH_*` variables), it no longer applies.
> - **Sign-in as built** (Phase 3, [authentication.md](authentication.md)) replaces §3.5: the API reads the public keys from the `"jwks"` table instead of over HTTP, and issuer and audience are fixed names. No middleware and no `/auth/callback` route.
> - **Emails** go through SMTP, from a mailbox on the owner's domain, instead of Resend (which stores its data in the United States). This also applies to the rate alerts of Phase 4.
> - **Variables of Phase 5:** `DATABASE_URL`, `DATABASE_URL_WEB`, `BETTER_AUTH_SECRET`, `SMTP_*`, `EMAIL_FROM`, `CRON_SECRET`, `FRED_API_KEY`. See [deployment.md](deployment.md).
> - **Before the switch of Phase 5**, bring the migrations that exist only on `neon-migration` (003 and later) to `main` in a PR of their own, so that Deploy to Neon applies them before the new code needs them.
> - **Done:** Phase 1 ([#296](https://github.com/alahaouas/credit-simulator/pull/296)), Phase 2 ([#297](https://github.com/alahaouas/credit-simulator/pull/297)), Phase 3 ([#298](https://github.com/alahaouas/credit-simulator/pull/298)).
> - **Phase 4 as built:** [rate-alerts.md](rate-alerts.md). The same PR removes the Supabase folder, workflows and docs from `neon-migration`, so the files linked below exist only on `main` until the switch.

## 1. Objectives & Constraints

| Goal / Constraint | Detail |
|---|---|
| **Why** | Supabase's free plan caps active projects per owner and pauses projects after ~7 days of inactivity (requiring a keep-alive workflow). Neon's free plan allows up to 100 projects, scales compute to zero without disabling the project, and matches the repo's minimal database/auth footprint. |
| **Is it still worth it?** | The December 2026 outage came from the keep-alive workflow being disabled. It has run daily again since 2026-12-27, so staying on Supabase free costs nothing and needs no code change. Migrate only if the project limit or the dependence on keep-alive is still a problem (see §7). |
| **Target monthly cost** | **$0/month** — Neon Free (100 projects, 100 CU-hours/project/month, 1 GB storage, 10 branches, scale-to-zero after 5 min) + Vercel Hobby (existing `web` + `api` Services) + Upstash Redis Free (existing) + Resend Free (transactional emails). **Not included:** a domain name, needed to email anyone but yourself reliably (see §3.7). Re-verify current provider limits before starting. |
| **Zero data loss** | Preserve existing production user data (`simulations`, `user_preferences`, `api_keys`, `rate_alerts`) and existing `csim_*` API keys. |
| **No API contract breakage** | All `/api/*` paths, JSON payloads, HTTP status codes (including 401 vs 503 fail-closed auth semantics), and OpenAPI schemas stay unchanged. One intended exception: a malformed id returns 404 instead of today's 500. |
| **Production keeps working at every merge** | Vercel deploys each merge to `main`. Phases 2 to 4 therefore go to an integration branch, and reach `main` in one merge at cut-over (see §4). |
| **Keep CI gates green on every PR** | `ruff`, `pytest` (≥ 90% branch coverage on `src/` + `api/`), `pip-audit`, `npm audit --audit-level=high` (dev-inclusive, 0 baseline), `npm run typecheck` (TypeScript 7 native) + `next build` (TS 6), `npm run check:routes`, `test_ts_openapi_contract.py`, and Playwright E2E. |
| **Reversible until final decommission** | Keep the Supabase project (not deleted) for 2 weeks after the cut-over as the rollback path. |

---

## 2. Current Supabase Footprint (Audited 2026-12-27)

| Area | Files | What Supabase Does Today |
|---|---|---|
| **Database schema** | `supabase/migrations/001`–`010` | 4 tables (`simulations`, `user_preferences`, `api_keys`, `rate_alerts`), FKs to `auth.users(id)`, `CHECK` constraint (`007`), share-token partial unique index (`005`) & expiry (`008`), `user_id` indexes (`009`), Postgres RPC `get_user_simulation_stats` (`010`), RLS policies (`auth.uid() = user_id`), PostgREST grants. |
| **API DB client** | [`api/db.py`](../api/db.py) | Singleton `supabase-py` client using `SUPABASE_SERVICE_ROLE_KEY` (bypasses RLS). |
| **API data access** | [`api/auth.py`](../api/auth.py), [`api/routes/simulate.py`](../api/routes/simulate.py), [`api/routes/history.py`](../api/routes/history.py), [`api/routes/share.py`](../api/routes/share.py), [`api/routes/preferences.py`](../api/routes/preferences.py), [`api/routes/api_keys.py`](../api/routes/api_keys.py), [`api/routes/alerts.py`](../api/routes/alerts.py) | **22** `db.table(...)` calls + **1** `db.rpc("get_user_simulation_stats")` call. All ownership scoping is enforced in SQL predicates (`user_id = ...`). |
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

| Criterion | Option A: **Neon Auth** (Managed Better Auth) — *Rejected: needs Next 16* | Option B: Self-Hosted **Better Auth** in `web/` — *Chosen* |
|---|---|---|
| **Cost** | $0/month (included on Neon Free, supports Magic Links + JWKS). | $0/month. |
| **Next.js version** | **Open:** [`@neon/auth`](https://neon.com/docs/auth/quick-start/nextjs-api-only) 0.10.0 declares the optional peer `next >= 16`; this repo is on 15.5. Neon's guide mentions `middleware.ts` for earlier versions, so it may work. | `better-auth` accepts Next 14, 15 and 16. |
| **Next.js DB driver** | None — `@neon/auth` proxies to `NEON_AUTH_BASE_URL` over HTTPS. | Must add `pg` or `@neondatabase/serverless` + `DATABASE_URL` secret to `web/`. |
| **JWKS on Preview deploys** | Hosted on `*.neon.tech` — reachable from FastAPI even when Vercel Standard Protection guards Preview URLs. | Hosted on Next.js `/api/auth/jwks` — blocked by Vercel Auth on Preview deploys unless FastAPI reads the `jwks` table directly from Postgres. |
| **Neon branching** | Auth state (`neon_auth` schema) clones with each branch. Afterwards every branch has its **own users and its own auth URL**. | Requires applying Better Auth tables via migrations on each branch. |
| **Magic-link email** | Shared sender for development only; custom SMTP (Resend) or a `send.magic_link` webhook for production (see §3.7). | Direct Resend `fetch()` inside `sendMagicLink` callback. |
| **User UUID preservation** | Neon Auth generates new user IDs on first sign-in → `user_id` is remapped across the 4 tables through a table of old and new ids. | Users can be inserted with their exact Supabase UUID. |
| **FastAPI verification** | **Identical in both options:** `PyJWT[crypto]` + `PyJWKClient`; the JWKS URL, issuer and audience are derived from `NEON_AUTH_BASE_URL` (§3.5). | Same (or direct `jwks` table query), with the JWKS URL, issuer and audience derived from `BETTER_AUTH_URL`. |

> [!IMPORTANT]
> **Phase 0 Gate (spike):** Before writing migration PRs, verify in a throwaway branch that `@neon/auth` (the package was renamed; `@neondatabase/auth` stops at 0.7.0-beta):
> 1. Installs on Next 15.5 without `--legacy-peer-deps` or an override, and signs in, refreshes and signs out there.
> 2. Passes `npm audit --audit-level=high` (0 high/critical advisories), `npm run typecheck` (TS 7 native) and `next build` (TS 6).
> 3. Issues magic links and exposes `/.well-known/jwks.json` verifiable by `PyJWT[crypto]` (`EdDSA`).
> 4. Has a `neon_auth."user".id` column of a known type (`uuid` vs `text`), so that FK constraints in `db/migrations/` match.
>
> If (1) fails, either upgrade to Next 16 first, as its own PR, or switch to **Option B (Self-Hosted Better Auth)**. If (2), (3) or (4) fails, switch to Option B. Phases 1, 2 and 4 and the FastAPI JWT verification do not change; phase 5 is simpler, because user ids are kept.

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
- **Connection lifecycle:** Open the connection when the first query of a request runs, not when the dependency is resolved. `optional_user` depends on `get_db`, so connecting up front would wake Neon on every anonymous `/api/simulate` call, use compute hours, and make simulations fail when Neon is unavailable. Close it at the end of the request. Retry the connection once on a transient `OperationalError` (scale-to-zero wake-up).
- **Database role:** The API uses its own role, not Neon's default owner: read and write on the four application tables, read-only on `id` and `email` of the users table, no right to change the schema. The owner role is used only by migrations.
- **Migrations URL (`DATABASE_URL_DIRECT`):** Use Neon's **direct (unpooled)** endpoint so DDL/transactional migrations do not go through PgBouncer.

#### 3.4 Data Access Layer (`api/repo.py`) & Serialization Invariants

Replace all 22 `db.table(...)` + 1 `db.rpc(...)` calls with a dedicated repository module (`api/repo.py`) using parameterized SQL (`%s` placeholders):

- **Type normalization at the repo boundary:** `psycopg` returns `uuid.UUID` and `datetime.datetime`, whereas `supabase-py` (PostgREST JSON) returned `str`. `api/repo.py` must convert `UUID → str(v)` and `datetime → v.isoformat()` so every route and Pydantic response model keeps its exact contract.
- **Invalid UUID handling:** A malformed id in the path (e.g. `GET /api/simulations/not-a-uuid`) makes the database raise an error that nothing catches, so the API answers **500** today. Validate the syntax in `api/repo.py` and return `None` / `False`, so that these routes answer **404**. This is an intended change of behaviour.
- **Stats aggregation (`010_simulation_stats_rpc.sql`):** Move the exact SQL from `010_simulation_stats_rpc.sql` directly into `repo.get_user_simulation_stats(user_id)` as a single parameterized query. This removes the RPC-plus-Python-fallback dual path in [`api/routes/history.py`](../api/routes/history.py) while preserving exact Postgres `numeric` arithmetic.
- **Search query hardening:** Replace PostgREST's `.or_(f"name.ilike.%{safe_like}%,tags.cs.{{{safe}}}")` with clean parameterized SQL:
  `(name ILIKE %s ESCAPE '\' OR tags @> ARRAY[%s]::text[])`
- **Preferences `updated_at`:** `INSERT INTO user_preferences ... ON CONFLICT (user_id) DO UPDATE SET ..., updated_at = now()`.
- **Counts:** Replace `SELECT id` + `len()` in `alerts.py` and `api_keys.py` with `SELECT count(*)`.
- **RLS:** Dropped: only the FastAPI backend reaches the database. Ownership then rests on the `user_id = %s` filters alone, so: the restricted role of §3.3, Neon's Data API left disabled, and for every repository method that takes a user id, a test that user A cannot read, change or delete user B's row.
- **JSONB:** Wrap `inputs`, `result` and `schedule` in `psycopg.types.json.Jsonb` when writing.

#### 3.5 FastAPI Authentication (`api/auth.py`)

Keep the exact `optional_user` / `require_user` signatures and fail-closed semantics:

| Input / Condition | Behavior |
|---|---|
| No `Authorization` / `X-Api-Key` | Returns `None` (`require_user` → 401). |
| `Bearer <jwt>`, `NEON_AUTH_BASE_URL` unset | Raises **503** (`Authentication service not configured`). |
| `Bearer <jwt>`, expired / bad signature / bad `iss` or `aud` / missing `sub` | Returns `None` (`require_user` → 401; `/api/simulate` → anonymous 200 without saving). |
| `Bearer <jwt>`, JWKS fetch error / timeout / unreachable (`PyJWKClientConnectionError` / network error) | Raises **503** (`Authentication service error`) — preserves fail-closed rule. |
| `Bearer <jwt>`, key id (`kid`) absent from the key set | Returns `None`. PyJWT raises `PyJWKClientError`, the **parent** class of `PyJWKClientConnectionError`: catch the connection error first (503), then the parent. |
| `X-Api-Key` malformed | Fast-rejected before PBKDF2 → `None` (401). |
| `X-Api-Key` valid format | `limit_api_key_attempts(request)` → PBKDF2-HMAC-SHA256 → `repo.find_api_key_by_hash(key_hash)` → best-effort `touch_api_key_last_used`. DB error → **503**. |

- **Dependency:** `PyJWT[crypto]>=2.10` (the `crypto` extra brings `cryptography`, needed for `EdDSA`).
- **Issuer and audience are mandatory:** Neon sets both `iss` and `aud` to the [origin of the auth URL](https://neon.com/docs/auth/guides/plugins/jwt), without its path. Derive the JWKS URL, the issuer and the audience from the single variable `NEON_AUTH_BASE_URL`. PyJWT does not check the issuer when none is passed.
- **Caching:** One `PyJWKClient(jwks_url, cache_keys=False, lifespan=3600, timeout=5)` per process. Do not set `cache_keys=True`: that cache has no time limit, so a key Neon withdraws would stay trusted for as long as the instance lives. The key set itself is cached for an hour either way.
- **Unknown `kid`:** PyJWT downloads the key set again for each one, so anyone could force one outgoing request (up to 5 s) per made-up token, before the rate limiter runs. Allow at most one such refetch a minute per process.
- **Sign-out:** Tokens are checked without calling Neon, so one already issued stays valid after sign-out until it expires (15 minutes). Accepted.

#### 3.6 Rate Alerts Job (Replacing Supabase Edge Function + `pg_cron`)

- **New modules:**
  - `api/jobs/rate_alerts.py` — ports [`handler.ts`](../supabase/functions/rate-alerts/handler.ts) + [`logic.ts`](../supabase/functions/rate-alerts/logic.ts) to Python using `Decimal` (no micro-unit integer workaround needed) and **reuses the Python rate sources** (eliminating duplicated ECB/BoE/FRED fetchers). Do not call `fetch_rate` alone: its `@functools.cache` never expires, so a warm instance would compare alerts with an old rate. Go through the 12-hour cache of `api/rate_cache.py` ([#294](https://github.com/alahaouas/credit-simulator/pull/294)), moving the fetch-or-cache logic out of the refresh route so that both share it.
  - Fetches the countries in parallel: the ECB was measured taking 5 to 22 s per request.
  - Claims each alert before sending, so that two overlapping runs cannot email the same person twice: `UPDATE rate_alerts SET last_notified_at = now() WHERE id = %s AND (last_notified_at IS NULL OR last_notified_at < %s) RETURNING id`. If the email fails or Resend is not configured, restores the previous value.
  - Joins `rate_alerts` with the auth users table (`neon_auth."user"` or `public."user"`) in a single query (`repo.list_active_rate_alerts_with_email()`), replacing the N+1 `auth.admin.getUserById` calls.
  - Sends emails via Resend (`requests.post("https://api.resend.com/emails", timeout=10)`).
- **Internal endpoint:** `POST /api/internal/rate-alerts/run` (`include_in_schema=False` so it stays out of `/api/docs` and `test_ts_openapi_contract.py`), guarded by `hmac.compare_digest(x_cron_secret, CRON_SECRET)` (fail-closed 401/503).
- **Scheduler:** `.github/workflows/rate-alerts.yml` running daily at `0 9 * * *` UTC + `workflow_dispatch`, calling `curl --fail-with-body --max-time 280 -X POST -H "x-cron-secret: $CRON_SECRET" "$SITE_URL/api/internal/rate-alerts/run"`.
  - No `--retry`: curl also retries after a timeout, while the first run may still be going. Vercel Hobby allows a function [300 s](https://vercel.com/docs/functions/configuring-functions/duration).
  - *Note:* GitHub disables scheduled workflows after 60 days of zero repo commits (same caveat as `supabase-keepalive.yml`). If desired later, evaluate Vercel Cron (`GET` endpoint) if supported on Vercel Services.

#### 3.7 Email and Domains

- **A domain is needed for production.** Neon's shared sender (`auth@mail.myneon.app`) is [for development and testing](https://neon.com/docs/auth/production-checklist#email-provider) and is rate limited. Resend, used as custom SMTP and for rate alerts, requires a [verified domain](https://resend.com/docs/dashboard/domains/introduction), and `vercel.app` cannot be verified. The default sender in the current code, `alerts@creditsimulator.app`, only works if that domain is yours.
- **Trusted domains:** Add the production URL in Neon's [auth settings](https://neon.com/docs/auth/guides/configure-domains), and disable "Allow Localhost" on the `main` branch.
- **Link lifetime:** Magic links expire after 5 minutes by default (configurable from 5 to 1440). Set it so that a slow email does not make sign-in fail.

---

## 4. Phased Implementation Plan (PR-by-PR)

Each phase is one PR, with these bases:

| Phase | Base branch | Why |
|---|---|---|
| 1 | `main` | Adds files only; nothing in production uses them. |
| 2, 3, 4 | `neon-migration` (integration branch) | On `main`, each would break production: the API would read a `DATABASE_URL` that is unset or empty of data, or accept only tokens nobody has yet. CI already runs on PRs to any branch. |
| 5 | `neon-migration` → `main` | One merge, at cut-over. |
| 6 | `main` | Cleanup. |

Merge `main` into `neon-migration` at least before each phase. In Vercel, scope the Neon variables of the `dev` branch to Preview. Supabase and its keep-alive workflow stay untouched until Phase 6.

### Phase 0 — Neon Provisioning & Auth Spike (0.5 day, no code merged)
1. Create Neon project `credit-simulator` in **AWS `eu-central-1` (Frankfurt)** (co-located with Vercel functions and Upstash Redis), with branches `main` (prod) and `dev` (local + CI).
2. Enable Neon Auth on `credit-simulator` and run the 30-minute spike:
   - Verify `@neon/auth` installs and works on Next 15.5, and passes `npm audit --audit-level=high`, `npm run typecheck` (TS 7), and `next build` (TS 6).
   - Verify Magic Link flow + email delivery (shared sender, then Resend SMTP) + `/.well-known/jwks.json` verification with `PyJWT[crypto]`.
   - Record the exact `neon_auth."user"` schema (`id` column type: `uuid` vs `text`, `email` column name).
3. Lock decision: **Option A (Neon Auth)** or **Option B (Self-Hosted Better Auth)**.
4. Count the production users: `auth.users`, and the distinct `user_id` values in each table. If anyone else has an account, find out how to create their Neon Auth user without them signing in (Phase 5, step 5). If that is not possible, choose Option B, which keeps the ids.

### Phase 1 — Schema, Migration Runner & Neon CI Setup (PR 1 — 0.5 day)
- Create `db/migrations/001_initial_schema.sql` translating `supabase/migrations/001`–`009`:
  - `simulations` (with `name`, `tags`, `share_token`, `share_token_expires_at`, partial unique index, `user_id` index)
  - `user_preferences` (PK `user_id`)
  - `api_keys` (unique `key_hash`, `user_id` index)
  - `rate_alerts` (`CHECK` constraint `rate_alerts_target_rate_valid`, `user_id` index)
  - Drop RLS policies, `auth.users` FK, and Supabase role grants. (Add FK to `neon_auth."user"(id)` or `public."user"(id)` once auth tables exist.)
- Create the restricted API role and its grants (§3.3) in a migration; set its password outside the repository.
- Add `scripts/migrate.py` (~50 lines, `psycopg`, tracks applied files in `schema_migrations`, runs against `DATABASE_URL_DIRECT`, idempotent).
- Add `.github/workflows/deploy-neon.yml` (modeled on `deploy-supabase.yml` with `workflow_run` on CI + `ref: main` + `workflow_dispatch`). From then on it is the only way migrations reach production.
- Add `docs/neon-setup.md`.
- **Acceptance criteria:** `python scripts/migrate.py` succeeds twice in a row (idempotent) on Neon `dev` branch; all tables, constraints, and indexes exist.

### Phase 2 — FastAPI Repository & `psycopg` Data Layer (PR 2 — 1 to 1.5 days)
- Update [`pyproject.toml`](../pyproject.toml): add `psycopg[binary]>=3.2` (keep `supabase` temporarily until Phase 3 switches Bearer verification).
- Update [`api/db.py`](../api/db.py) to read `DATABASE_URL`, manage `psycopg` connections (`prepare_threshold=None`, `connect_timeout=10`, 1 connect retry on transient cold-start error), and provide `get_repo` / `require_repo`.
- Create `api/repo.py` covering the 22 table calls and the stats query, with UUID/ISO-datetime normalization and invalid-UUID → `None` guards.
- Refactor all 6 route modules (`alerts`, `api_keys`, `history`, `preferences`, `share`, `simulate`) + `api/auth.py` (API-key path only) to call `repo.*`.
- Rewrite [`tests/api/conftest.py`](../tests/api/conftest.py) and API unit tests to use a lightweight `FakeRepo` (replacing fragile `MagicMock` chains) + add unit tests for `api/repo.py` and `api/db.py`.
- Add **required** integration tests of `api/repo.py` against a real Postgres service container in the `python` CI job, with `db/migrations/` applied. `FakeRepo` cannot catch SQL mistakes, and the risk is in the SQL: tag search, JSONB values, stats query, upsert, ownership filters. A container is free and, unlike a Neon branch, needs no secret on pull requests (the repository is public).
- **Acceptance criteria:** `pytest` passes with ≥ 90% branch coverage; `ruff` and `pip-audit` pass; OpenAPI contract tests unchanged and green; an anonymous simulation succeeds with the database unreachable.

### Phase 3 — Auth Migration (Web + FastAPI JWT Verification) (PR 3 — 1.5 to 2 days)
- **FastAPI (`api/auth.py`):**
  - Add `PyJWT[crypto]>=2.10` to [`pyproject.toml`](../pyproject.toml); remove `supabase`.
  - Replace `db.auth.get_user(token)` with `PyJWKClient` + `jwt.decode(..., algorithms=["EdDSA"], issuer=..., audience=..., options={"require": ["exp", "sub", "iss", "aud"]})`, configured as in §3.5.
  - Update [`tests/api/test_auth.py`](../tests/api/test_auth.py) to test real signed EdDSA tokens (valid, expired, wrong signature, wrong issuer, wrong audience, unknown `kid` → 401 with at most one refetch, missing `NEON_AUTH_BASE_URL` → 503, unreachable JWKS → 503).
- **Routing & Config:**
  - Update [`vercel.json`](../vercel.json) to route `/api/auth/(.*)` → `services.web` before `/api/(.*)` → `services.api`.
  - Update [`web/next.config.mjs`](../web/next.config.mjs): exclude `/api/auth` from dev rewrite, tighten CSP `connect-src` to `'self'`, remove `@supabase/*` from `optimizePackageImports`.
- **Web Auth Implementation:**
  - Install `@neon/auth` (or `better-auth` + DB driver if Option B); remove `@supabase/ssr` & `@supabase/supabase-js`; regenerate [`web/THIRD-PARTY-NOTICES.md`](../web/THIRD-PARTY-NOTICES.md).
  - Replace `web/lib/supabase.ts` & `web/lib/supabase-server.ts` with `web/lib/auth.ts` & `web/lib/auth-server.ts`, preserving:
    - `withAuthTimeout` (15s timeout) + single retry on transient failure in `signInWithMagicLink`
    - `getOptionalAccessToken()` (5s timeout, fail-open to `undefined` for public pages)
    - `getAccessToken()` (returns JWT for Bearer header)
    - `signOut()`
  - Add `web/app/api/auth/[...path]/route.ts`.
  - Update `web/app/auth/page.tsx` and `web/app/auth/callback/route.ts` (preserve `safeRedirectPath`, 30s resend cooldown, localized errors).
  - Update [`web/middleware.ts`](../web/middleware.ts) (keep `runtime: 'nodejs'`).
  - Migrate all 10 web call sites (`page`, `alerts`, `compare`, `history`, `preferences`, `settings`, `SignOutButton`, `SimulatorForm`, `useShareToken`, `userPreferences`).
- **Tests & CI:**
  - Update [`web/e2e/fixtures.ts`](../web/e2e/fixtures.ts) and Playwright specs (`auth`, `alerts`, `compare`, `history`, `preferences`, `settings`, `simulate`) to mock `/api/auth/**` instead of `sb-*-auth-token` + `**/auth/v1/**`.
  - Update [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) placeholder env vars (`NEON_AUTH_BASE_URL`, `NEON_AUTH_COOKIE_SECRET`).
- **Acceptance criteria:** Full preview deployment on Vercel passes end-to-end magic-link sign-in, session persistence, sign-out, and Bearer-authenticated API calls; all 4 CI jobs (`changes`, `python`, `web`, `e2e`) are green.

### Phase 4 — Rate Alerts Job Migration (PR 4 — 0.5 to 1 day)
- Implement `api/jobs/rate_alerts.py` + `POST /api/internal/rate-alerts/run` (`include_in_schema=False`), as described in §3.6.
- Add comprehensive unit tests (`tests/api/test_rate_alerts_job.py`) covering:
  - missing/wrong `x-cron-secret` → 401 (fail-closed when `CRON_SECRET` unset)
  - 7-day cooldown with 1-hour tolerance
  - `Decimal` threshold boundary (`current <= target` triggers; `current > target` skips)
  - missing `RESEND_API_KEY` (skips without updating `last_notified_at`)
  - per-alert failure isolation (one failing email does not abort remaining alerts)
  - DB / fetcher errors
  - an alert already claimed by another run is skipped; a failed email restores the previous `last_notified_at`
  - a rate older than the cache's limit is fetched again
- Add `.github/workflows/rate-alerts.yml` (daily `0 9 * * *` + `workflow_dispatch`). GitHub runs both triggers only from `main`, so it starts by itself at cut-over.
- Remove the `supabase/functions/rate-alerts` check from [`tests/api/test_ts_openapi_contract.py`](../tests/api/test_ts_openapi_contract.py) and the Deno unit test step from [`.github/workflows/ci.yml`](../.github/workflows/ci.yml).
- **Acceptance criteria:** `pytest` ≥ 90% branch coverage; calling the endpoint of a local API connected to the Neon `dev` branch sends a test email via Resend and updates `last_notified_at`.

### Phase 5 — Production Data Migration & Cut-Over (0.5 day, manual runbook)

Rehearse steps 3 to 6 once against the Neon `dev` branch.

1. **Prepare Neon `main`:** Check that `deploy-neon.yml` applied the schema. Add the production URL to the trusted domains.
2. **Add the new Vercel production variables.** They are ignored by the current code. **Keep the Supabase ones** until Phase 6: the rollback uses them.
   - API: `DATABASE_URL` (pooled, restricted role), `NEON_AUTH_BASE_URL` (of the `main` branch), `CRON_SECRET`, `RESEND_API_KEY`, `RESEND_FROM`, `FRED_API_KEY`.
   - Web: `NEON_AUTH_BASE_URL`, `NEON_AUTH_COOKIE_SECRET` (or `BETTER_AUTH_SECRET`, `BETTER_AUTH_URL`, `DATABASE_URL`, `RESEND_API_KEY` for Option B).
   - GitHub Actions secrets: `DATABASE_URL_DIRECT` (for `deploy-neon.yml`, set in Phase 1), `CRON_SECRET` (for `rate-alerts.yml`).
3. **Freeze writes in Supabase**, so that nothing is lost between the export and the switch: `REVOKE INSERT, UPDATE, DELETE` on the four tables from `service_role`, and unschedule the `pg_cron` alert job. Simulations still work during the freeze, but are not saved to history. Note the start time.
4. **Export Supabase data:** From `dqfdjtrcxobhwdnxmorh`, export `simulations`, `user_preferences`, `api_keys` and `rate_alerts` (data only), plus `(id, email)` from `auth.users`. The export contains personal data and key hashes: keep it out of the repository and delete it in Phase 7.
5. **Create the users in Neon `main`:**
   - *Option A (Neon Auth):* Each user must exist in the `main` branch's auth. Sign in with a local web app whose `NEON_AUTH_BASE_URL` is the one of `main`, with "Allow Localhost" enabled for that time. A sign-in through a preview connected to `dev` creates an id that does not exist in `main`. Then build a table `user_id_map(old_id, new_id)` by matching emails, and **keep it for the rollback**.
   - *Option B (Better Auth):* Insert the users directly with their Supabase id and email. No mapping is needed.
6. **Import and verify, in one transaction:** Load the four tables, replace `user_id` through `user_id_map`, and add the FK constraints. Commit only if the row counts match Supabase per table, no `user_id` is missing from the map, and `key_hash` and JSONB values are unchanged.
7. **Switch:** Merge `neon-migration` into `main`. Vercel deploys it. Everyone has to sign in again.
8. **Smoke test** (below). If it fails, roll back (§6); the freeze ends with either outcome.

**Production smoke test checklist:**
   - [ ] An anonymous simulation works.
   - [ ] Magic-link sign-in + `/auth/callback?next=/history` redirect works; check zero browser CSP errors.
   - [ ] Existing history, stats (`/api/simulations/stats`), preferences, share links, and rate alerts load.
   - [ ] Run new simulation → saved to `/history` → create & revoke share link → delete simulation.
   - [ ] Existing `csim_*` API key still authenticates against `GET /api/alerts`.
   - [ ] Sign-out clears session and tab storage.
   - [ ] Trigger `rate-alerts.yml` via `workflow_dispatch` and verify 200 JSON response.

### Phase 6 — Cleanup (PR 5 — 0.5 day, after cut-over is verified)
- Remove `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` from Vercel.
- *(Done with Phase 4.)* Delete `supabase/` directory, `.github/workflows/deploy-supabase.yml`, `.github/workflows/supabase-keepalive.yml`, and [`docs/supabase-setup.md`](supabase-setup.md).
- Update [`CLAUDE.md`](../CLAUDE.md), [`docs/deployment.md`](deployment.md), [`docs/security-headers.md`](security-headers.md), [`docs/api.md`](api.md), [`docs/rate-limiting.md`](rate-limiting.md), [`TODO.md`](../TODO.md), and [`README.md`](../README.md).
- Pause (do not delete) Supabase project `dqfdjtrcxobhwdnxmorh`.

### Phase 7 — Decommission (After 2 Weeks Stable)
- Confirm zero auth/DB/cron errors over 14 days.
- Delete Supabase project `dqfdjtrcxobhwdnxmorh` (irreversible), the export files and `user_id_map`, and remove stale `SUPABASE_*` GitHub Actions secrets.

---

## 5. Risks & Mitigations

| Risk | Severity | Mitigation |
|---|---|---|
| **`/api/auth/*` routed to FastAPI instead of Next.js** | High | Explicitly add `{ "source": "/api/auth/(.*)", "destination": { "service": "web" } }` *before* `/api/(.*)` in `vercel.json` and exclude `/api/auth` in `web/next.config.mjs`. Verify on Preview deploy before cut-over. |
| **`psycopg` prepared statement errors under PgBouncer** | High | Always set `prepare_threshold=None` on runtime connections using Neon's `-pooler` URL; run DDL migrations on the direct unpooled URL (`DATABASE_URL_DIRECT`). |
| **`UUID` / `datetime` type drift vs PostgREST JSON** | Medium | Normalize all `UUID` → `str` and `datetime` → ISO-8601 `str` inside `api/repo.py`; guard malformed UUID path params so routes return 404 instead of 500. |
| **`@neon/auth` does not work on Next 15.5, or fails `npm audit` / TS 7 typecheck** | High | Phase 0 gate; upgrade to Next 16 first, or use self-hosted Better Auth, without impact on Phases 1, 2 or 4. |
| **Production broken by a partial merge** | High | Phases 2 to 4 stay on `neon-migration` until cut-over (§4). |
| **Sign-in or alert emails not delivered** | High | A verified domain and custom SMTP before cut-over (§3.7). |
| **Rows attached to a user id of the wrong Neon branch** | High | Create users in `main`; the import transaction fails if an id is not in `user_id_map`. |
| **Duplicate alert emails** | Medium | Claim each alert before sending; no `curl --retry` (§3.6). |
| **Neon scale-to-zero cold start (~300–800 ms)** | Low | Use `connect_timeout=10` and a single transient connection retry in `api/db.py`; acceptable for low-traffic personal usage. |
| **GitHub Actions disables `rate-alerts.yml` after 60 idle days** | Low | Document in `docs/neon-setup.md` / `TODO.md`; optionally revisit Vercel Cron if Services adds support. |

---

## 6. Rollback Plan (Valid Until Phase 7)

1. If Supabase was already paused (Phase 6 done), restore the project in its dashboard, and put the `SUPABASE_*` / `NEXT_PUBLIC_SUPABASE_*` variables back in Vercel.
2. Disable `rate-alerts.yml`. Undo the freeze: `GRANT INSERT, UPDATE, DELETE` on the four tables to `service_role`, and schedule the `pg_cron` alert job again.
3. Redeploy the last deployment made before the cut-over (Vercel's rollback), then revert the cut-over merge on `main`. That commit contains Phases 2 to 4 together, so one revert is enough.
4. Copy the changes made on Neon since the cut-over back to Supabase, replacing the ids through `user_id_map` (Option A):
   - **new and changed rows**, in all four tables;
   - **deleted rows**, by comparing ids with the export. This matters most for `api_keys`: otherwise a key revoked since the cut-over works again.
5. Check that the workflow "Supabase Keep-Alive", which the revert brings back, is enabled.

---

## 7. Open Decisions

None. The decisions taken are at the top of this document.
