// Better Auth configuration. Server only: app/api/auth/[...path]/route.ts is the one user.
import { betterAuth } from 'better-auth'
import { APIError } from 'better-auth/api'
import { jwt, magicLink } from 'better-auth/plugins'
import type { Pool } from 'pg'
import { magicLinkEmail, type Email } from './magicLinkEmail.ts'

// Same values in api/tokens.py, which verifies the tokens.
export const TOKEN_ISSUER = 'credit-simulator'
export const TOKEN_AUDIENCE = 'credit-simulator-api'

const LINK_MINUTES = 15
const MAX_PENDING_LINKS_PER_HOUR = 5
const DAY = 24 * 60 * 60

export interface AuthOptions {
  pool: Pool
  secret: string
  /** Origin that links in emails point to. */
  baseURL: string
  /** Other origins this deployment answers on. */
  trustedOrigins?: string[]
  sendEmail: (email: Email) => Promise<void>
}

export function createAuth({ pool, secret, baseURL, trustedOrigins, sendEmail }: AuthOptions) {
  return betterAuth({
    appName: 'Credit Simulator',
    database: pool,
    secret,
    baseURL,
    trustedOrigins,
    session: { expiresIn: 30 * DAY, updateAge: DAY },
    advanced: {
      database: { generateId: 'uuid' },
      // Vercel overwrites this header with the real client address.
      ipAddress: { ipAddressHeaders: ['x-real-ip'] },
    },
    rateLimit: {
      enabled: true,
      // Memory is not shared between serverless instances.
      storage: 'database',
      // Without a session cookie these two would otherwise query the database only to
      // count the call, for every anonymous simulation.
      customRules: { '/token': false, '/sign-out': false },
    },
    plugins: [
      magicLink({
        expiresIn: LINK_MINUTES * 60,
        storeToken: 'hashed',
        sendMagicLink: async ({ email, url, metadata }) => {
          // The limit per address of the plugin does not stop many clients from
          // flooding one mailbox. This link is already in the table, hence ">".
          if ((await countPendingLinks(pool, email)) > MAX_PENDING_LINKS_PER_HOUR) {
            throw new APIError('TOO_MANY_REQUESTS', { message: 'Too many links requested' })
          }
          await sendEmail(magicLinkEmail(email, url, LINK_MINUTES, metadata?.locale))
        },
      }),
      jwt({
        jwt: {
          issuer: TOKEN_ISSUER,
          audience: TOKEN_AUDIENCE,
          // web/lib/auth.ts keeps a token for 10 minutes.
          expirationTime: '15m',
          // Only the user id ("sub"): the default payload is the whole user, email included.
          definePayload: () => ({}),
        },
      }),
    ],
  })
}

async function countPendingLinks(pool: Pool, email: string): Promise<number> {
  const { rows } = await pool.query<{ n: number }>(
    `select count(*)::int as n from "verification"
     where "createdAt" > now() - interval '1 hour'
       and case when "identifier" like 'magic-link:%'
         then lower("value"::jsonb ->> 'email') = lower($1) else false end`,
    [email],
  )
  return rows[0].n
}

type Env = Record<string, string | undefined>

/** Where links in emails point, and the other origins of this deployment. */
export function authOrigins(env: Env): { baseURL: string; trustedOrigins: string[] } {
  const https = (host: string | undefined) => (host ? `https://${host}` : undefined)
  const vercel =
    env.VERCEL_ENV === 'production'
      ? https(env.VERCEL_PROJECT_PRODUCTION_URL)
      : https(env.VERCEL_BRANCH_URL)
  const baseURL = env.BETTER_AUTH_URL || vercel
  if (!baseURL && env.VERCEL) throw new Error('BETTER_AUTH_URL is not set')
  const deployment = https(env.VERCEL_URL)
  return {
    baseURL: new URL(baseURL ?? `http://localhost:${env.PORT ?? '3000'}`).origin,
    trustedOrigins: deployment ? [deployment] : [],
  }
}

const ENDPOINTS = new Set([
  'POST sign-in/magic-link',
  'GET magic-link/verify',
  'GET token',
  'POST sign-out',
])

/** Better Auth has many more endpoints; the site only exposes the ones it uses. */
export function isExposed(method: string, pathname: string): boolean {
  return ENDPOINTS.has(`${method} ${pathname.replace(/^\/api\/auth\//, '')}`)
}
