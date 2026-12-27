# Sign-in

People sign in with a link sent by email. [Better Auth](https://www.better-auth.com/) runs inside the Next.js app and keeps users and sessions in Postgres.

## How it works

1. `/auth` posts the address to `/api/auth/sign-in/magic-link`. The server emails a link that works once, for 15 minutes.
2. The link opens `/api/auth/magic-link/verify`, which creates the user if needed, sets the session cookie and redirects to the page asked for. An invalid, used or expired link leads to `/auth?error=...`.
3. Pages call `getAccessToken()` (`web/lib/auth.ts`) before each request to the API. It exchanges the cookie for a token at `/api/auth/token` and reuses it for 10 minutes.
4. The API verifies the token (`api/tokens.py`) with the public key it reads from the `"jwks"` table.

| | |
|---|---|
| **Session** | HttpOnly cookie, 30 days, renewed when used. Signing out deletes it on the server. |
| **Token** | Ed25519 JWT, 15 minutes, contains only the user id. It stays valid until it expires, even after signing out. |

## Files

| File | Role |
|---|---|
| `web/lib/auth-server.ts` | Better Auth configuration and the list of exposed endpoints |
| `web/app/api/auth/[...path]/route.ts` | Route handler, database pool, SMTP |
| `web/lib/magicLinkEmail.ts` | Text of the email, in English and French |
| `web/lib/auth.ts` | Browser side: token, link request, sign-out |
| `api/tokens.py` | Token verification |

## Rules to keep

- **Only four endpoints are exposed** (`answerEarly`). Better Auth has many more; add one there only when the site uses it.
- **A visitor without a session cookie never reaches the database.** `answerEarly` answers them: every anonymous simulation asks for a token, and would otherwise wake Neon.
- **Issuer and audience** are the same constants in `web/lib/auth-server.ts` and `api/tokens.py`.
- **Do not keep a token in component state:** it expires. Call `getAccessToken()` before each action.
- **Limits:** 5 link requests a minute per address, and 5 links an hour per mailbox whoever asks, so that nobody can flood someone else's mailbox. Both are counted in the database.
- **Upgrading `better-auth`** can change its tables. `web/lib/auth-server.test.ts` compares them with `db/migrations` and fails if a migration is missing.

The variables to set are in [deployment.md](deployment.md).
