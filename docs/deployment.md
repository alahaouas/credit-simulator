# Deployment Guide

## Architecture

One Vercel project with two [Services](https://vercel.com/docs/services) (beta), declared in the root `vercel.json`:

```
                       ┌── /api/*  ──▶  api  (FastAPI, Python functions) ──▶  Neon (Postgres)
browser ──▶  Vercel  ──┤
                       └── /*      ──▶  web  (Next.js) ── /api/auth/* only ──▶  Neon (Postgres)
```

- The browser calls `/api/...` on the site's own origin: no CORS, and the CSP `connect-src` stays `'self'`.
- `/api/auth/*` is the one part of `/api` that the `web` service answers: Better Auth runs inside Next.js. Its rewrite must stay **before** the one of `/api/*` in `vercel.json`.
- The API receives the original path (`/api/simulate`), so its routes keep their `/api` prefix.
- No always-on server: functions start in about a second when idle, instead of Render's free-tier sleep of 50 s or more.
- Rate-limit counters live in Redis (Upstash), because each function instance has its own memory. See [rate-limiting.md](rate-limiting.md).

Both services send security headers. See [security-headers.md](security-headers.md).

---

## 1. Vercel project

### Settings

- **Root Directory**: `.` (the repository root, where `vercel.json` declares the services). Not `web`.
- **Framework Preset**: Services (detected from `vercel.json`).
- Each service's build settings come from the root `vercel.json` and framework detection. The dashboard has no build-command overrides for Services.

### Which branches deploy

Only `main` (production) and `neon-migration` (preview) deploy, set by `git.deploymentEnabled` in `vercel.json`. The free plan allows 100 deployments a day; on 2026-12-27 pushes to pull request branches used them all, and two merges to `main` did not go live.

- A branch deploys when at least one matching rule is `true`, so `"**": false` turns off every branch that is not named. `**` is needed because `*` does not match the `/` in `claude/...`.
- Vercel reads the file from the pushed commit: a branch created before this rule keeps deploying until it merges `main`.
- To get a preview of another branch, add it to the list on that branch, and remove it before merging.
- Remove `neon-migration` from the list once it is merged into `main`.

### Python entrypoint and dependencies

- `[tool.vercel] entrypoint = "api.vercel:app"` in `pyproject.toml`, repeated in `vercel.json`. `api/vercel.py` puts `src/` on the import path, then imports `api.main:app`.
- The API's runtime packages (`fastapi`, `pyjwt`, `psycopg`, `slowapi`, `redis`) are in `[project].dependencies`, because Vercel installs those; its docs do not say it installs optional extras. The `web` extra only holds `uvicorn`, for running the API locally.

### Environment variables

| Variable | Vercel type | Used by | Value |
|---|---|---|---|
| `NEXT_PUBLIC_SITE_URL` | **Config** | web | *Optional.* An override for the site’s origin, only needed for a custom domain that is not the project’s primary one. Unset, the origin comes from Vercel’s own `VERCEL_PROJECT_PRODUCTION_URL`. Feeds `metadataBase`, every canonical, `robots.txt` and the sitemap. See [seo.md](seo.md). |
| `DATABASE_URL` | Secret | api | Neon's **pooled** connection string, with the `credit_api` role. See [neon-setup.md](neon-setup.md). |
| `DATABASE_URL_WEB` | Secret | web | Neon's **pooled** connection string, with the `credit_web` role. A name of its own, because both services share the project's variables. |
| `BETTER_AUTH_SECRET` | Secret | web | 32 random bytes (`openssl rand -base64 32`), different for production and previews. Changing it signs everyone out and makes the signing key unreadable: delete the rows of `"jwks"` at the same time. |
| `BETTER_AUTH_URL` | Config | web | *Optional.* Origin that sign-in links point to. Unset, it is the production domain in production and the branch's address on previews. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` | Secret | web, api | SMTP account that sends the sign-in links and the rate alerts: Brevo (`smtp-relay.brevo.com`), with an SMTP key as the password, not an API key. Its blocking of unknown IP addresses must stay off, because Vercel's addresses change. Port 465 (the default) or 587; the connection is always encrypted. |
| `EMAIL_FROM` | Secret | web, api | Sender, e.g. `Credit Simulator <no-reply@example.com>`. A sender verified in Brevo, on an authenticated domain. |
| `CRON_SECRET` | Secret | api | 32 random bytes. The same value goes in the GitHub secret `CRON_SECRET`. See [rate-alerts.md](rate-alerts.md). |
| `FRED_API_KEY` | Secret | api | *Optional.* For the live rate of the United States. |
| `RATE_LIMIT_STORAGE_URL` | Secret | api | Upstash Redis URL (`rediss://...`). `REDIS_URL` is read as a fallback, which is the name the Upstash integration creates. |
| `TRUSTED_CLIENT_IP_HEADER` | Secret | api | `x-real-ip`: Vercel overwrites it with the real client address |
| `ALLOWED_ORIGINS` | Secret | api | optional, only for browser apps on other origins calling the API |

- Vercel refuses a `NEXT_PUBLIC_` variable of type *Secret* ("Remove the public framework prefix..."). Those names are inlined into the browser bundle, so they must be type **Config**. Never give a `NEXT_PUBLIC_` name to anything secret.
- Keep **Automatically expose System Environment Variables** on (Settings → Environment Variables): without it `VERCEL_PROJECT_PRODUCTION_URL` is missing and the origin silently falls back to `http://localhost:3000`. Disabling it also disables Skew Protection.
- Set an Actions **repository variable** `SITE_URL` (Settings → Secrets and variables → Actions → *Variables* → Repository variables) to the production origin: the IndexNow workflow runs outside Vercel, so it has neither variable. See [indexnow.md](indexnow.md).
- The public site is **https://credit-simulator-xi.vercel.app** (the bare `credit-simulator.vercel.app` is another account’s). Keep **Deployment Protection** on *Standard Protection*: with Vercel Authentication over production, every URL including `/robots.txt` answers `302` to `vercel.com/sso-api` and nothing is crawlable. The long `-alaeddine-haouass-projects` alias does `302`, which is harmless — check the host the site is served on. See [seo.md](seo.md).
- Leave `BACKEND_URL` unset on Vercel: it only feeds the local-dev `/api` rewrite in `next.config.mjs`.
- Environment-variable changes take effect on the next deployment.

### Rate-limit storage (Upstash Redis)

1. Vercel → **Storage** (or Marketplace) → **Upstash for Redis** → create a database on the free plan, in a region close to the functions (Frankfurt), and connect it to the project.
2. The integration adds `REDIS_URL` (and REST variables the API does not use). If it is named differently, copy its `rediss://` URL into `RATE_LIMIT_STORAGE_URL`.
3. With `TRUSTED_CLIENT_IP_HEADER` set and no storage URL, the rate-limited endpoints answer **503** instead of falling back to per-instance memory.

### After the first deploy

- Check `/api/docs`, run a simulation from the site, and sign in.

---

## 2. Local dev

API (from the repo root):

```bash
pip install -e ".[dev,web]"
python -m uvicorn api.main:app --reload     # http://localhost:8000
```

Set `DATABASE_URL` in the environment for sign-in, history and share links; simulations work without it. Without `RATE_LIMIT_STORAGE_URL` and `TRUSTED_CLIENT_IP_HEADER`, the limiter keeps counters in memory and keys on the peer address, which is right for one local process.

Web:

```bash
cd web
npm install
npm run dev        # http://localhost:3000, /api/* is rewritten to BACKEND_URL (default http://localhost:8000)
```

For sign-in, `web/.env.local` needs `DATABASE_URL_WEB`, `BETTER_AUTH_SECRET` and the `SMTP_*` and `EMAIL_FROM` variables of the table above. Without them the site works signed out.

---

## 3. Database and sign-in

- Database: [neon-setup.md](neon-setup.md).
- Sign-in: [authentication.md](authentication.md).
- Daily rate alerts: [rate-alerts.md](rate-alerts.md).

---

## 4. Render (retired)

The API ran on Render (free plan) until #257. The free instance slept after inactivity and took 50 s or more to wake, which is why it moved to Vercel. The Render service, its Blueprint and `render.yaml` were deleted after the cut-over was verified on production.

---

## 5. Post-deployment checklist

- [ ] Vercel Root Directory is `.` and both services built.
- [ ] Upstash Redis connected; `RATE_LIMIT_STORAGE_URL` (or `REDIS_URL`) and `TRUSTED_CLIENT_IP_HEADER=x-real-ip` set.
- [ ] A sign-in link arrives by email and signs in on the site's own domain.
- [ ] `/api/docs` loads on the site's own domain.
- [ ] An uptime service watches the site: see [monitoring.md](monitoring.md).
- [ ] `curl -sI https://credit-simulator-xi.vercel.app/robots.txt` returns `200`, not a `302` to `vercel.com/sso-api`.
- [ ] `/robots.txt` and `/sitemap.xml` show the real domain, not `localhost`.
- [ ] A simulation runs end-to-end, and the 11th heatmap call within a minute returns 429.
