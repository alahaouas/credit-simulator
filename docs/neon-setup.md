# Neon setup

The database of the site, since the move from Supabase. The history of that move is in [neon-migration-plan.md](neon-migration-plan.md).

## 1. Project

- **Region:** AWS Europe (Frankfurt), `aws-eu-central-1`, next to the Vercel functions and Redis.
- **Postgres:** 18. Keep the `postgres` image in `ci.yml` on the same major version.
- **Add-ons:** none. Sign-in uses [Better Auth](https://www.better-auth.com/) inside the Next.js app, not Neon's managed version, whose package requires Next.js 16.
- **Branches:** the default branch is production. Create a second one, `dev`, for local work and Vercel previews. A branch copies the data of its parent, so if production already has users, empty `"jwks"`, `"session"` and `"user"` in the new branch: previews must not hold real accounts, and cannot read a signing key encrypted with production's secret.

## 2. Schema

`db/migrations/*.sql` holds the schema, and `scripts/migrate.py` applies it. Each file runs once, in a transaction, and is recorded in the `schema_migrations` table.

- **Never edit or delete an applied file:** the script refuses. Add a new one with the next number.
- **Use the direct connection string**, of the owner role. The script refuses the pooled one (`-pooler` in the host name).

To apply it to a branch from your machine:

```powershell
python -m pip install "psycopg[binary]"
```

```powershell
$env:DATABASE_URL_DIRECT = Read-Host -MaskInput "Direct connection string"; python scripts/migrate.py; Remove-Item Env:DATABASE_URL_DIRECT
```

Production is migrated by the **Deploy to Neon** workflow, after CI passes on `main`. It needs the repository secret `DATABASE_URL_DIRECT` (GitHub → Settings → Secrets and variables → Actions). Until the secret exists, the workflow only prints a warning.

## 3. Roles

| Role | Used by | Can access |
|---|---|---|
| `credit_api` | FastAPI | `simulations`, `user_preferences`, `api_keys`, `rate_alerts`; `id` and `email` of `"user"`; the public keys of `"jwks"` |
| `credit_web` | Next.js (Better Auth) | `"user"`, `"session"`, `"account"`, `"verification"`, `"jwks"`, `"rateLimit"` |

Migrations create them without a password, so they cannot log in. Once per branch, set a long random password for each in Neon's SQL editor:

```sql
alter role credit_api with login password '<random password>';
alter role credit_web with login password '<another random password>';
```

The API reads its connection string from `DATABASE_URL`, and `api/repo.py` holds all its queries. The website reads `DATABASE_URL_WEB`. Each service's connection string is Neon's **pooled** one, with the role's name and password instead of the owner's.

A new table is not accessible to either role until a migration grants it.

## 4. Tests

`tests/db` and `web/lib/auth-server.test.ts` run against a real Postgres. CI starts one. Locally these tests are skipped unless `TEST_DATABASE_URL` points at a server where databases can be created. **Do not point it at Neon:** the tests create and drop databases.
