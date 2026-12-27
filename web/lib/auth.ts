// Browser side of sign-in. The session is an HttpOnly cookie that scripts cannot read;
// the API is called with a short-lived token obtained from it.

const AUTH_TIMEOUT_MS = 15_000
// The server issues tokens for 15 minutes (lib/auth-server.ts).
const TOKEN_REUSE_MS = 10 * 60_000

let cached: { token: string; until: number } | null = null
let pending: Promise<string | null> | null = null

if (typeof document !== 'undefined') {
  // Another tab may have signed out, or in as someone else, in the meantime.
  document.addEventListener('visibilitychange', () => { cached = null })
}

function authFetch(path: string, init?: RequestInit, timeoutMs = AUTH_TIMEOUT_MS) {
  return fetch(`/api/auth/${path}`, { ...init, signal: AbortSignal.timeout(timeoutMs) })
}

function post(path: string, body: unknown) {
  return authFetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

async function requestToken(timeoutMs: number): Promise<string | null> {
  const res = await authFetch('token', undefined, timeoutMs)
  if (res.status === 401) return null
  if (!res.ok) throw new Error(`token request failed: ${res.status}`)
  const { token } = await res.json() as { token: string }
  cached = { token, until: Date.now() + TOKEN_REUSE_MS }
  return token
}

/**
 * Token for the API, or null when signed out. Ask again before each action instead of
 * keeping it: it expires. Rejects when the session cannot be checked.
 */
export async function getAccessToken(timeoutMs = AUTH_TIMEOUT_MS): Promise<string | null> {
  if (cached && cached.until > Date.now()) return cached.token
  pending ??= requestToken(timeoutMs).finally(() => { pending = null })
  return pending
}

/**
 * For public pages, where signing in is optional: anyone who is signed out, or whose
 * session cannot be checked, carries on anonymously.
 */
export async function getOptionalAccessToken(): Promise<string | undefined> {
  try {
    return (await getAccessToken(5_000)) ?? undefined
  } catch (err) {
    console.warn('Could not check the session, continuing signed out:', err)
    return undefined
  }
}

export type MagicLinkResult = 'sent' | 'rate_limited' | 'failed'

/**
 * Email a sign-in link that leads to *nextPath*. Tries a second time when the request
 * gets no answer, which is more often a passing network problem than an outage, and
 * rejects when that fails too.
 */
export async function requestMagicLink(
  email: string,
  nextPath: string | null,
  locale: string,
): Promise<MagicLinkResult> {
  const send = () =>
    post('sign-in/magic-link', {
      email,
      callbackURL: nextPath ?? '/',
      // The server adds ?error=... to it when the link is invalid or has expired.
      errorCallbackURL: nextPath ? `/auth?next=${encodeURIComponent(nextPath)}` : '/auth',
      metadata: { locale },
    })
  const res = await send().catch(send)
  if (res.ok) return 'sent'
  return res.status === 429 ? 'rate_limited' : 'failed'
}

/** Rejects when the server did not confirm: the session cookie would still be valid. */
export async function signOut(): Promise<void> {
  // A token requested just before must not be kept after signing out.
  await pending?.catch(() => null)
  const res = await post('sign-out', {})
  if (!res.ok) throw new Error(`sign-out failed: ${res.status}`)
  cached = null
}
