import nodemailer from 'nodemailer'
import { Pool } from 'pg'
import { answerEarly, authOrigins, createAuth } from '@/lib/auth-server'
import type { Email } from '@/lib/magicLinkEmail'

export const dynamic = 'force-dynamic'

function mailer(): (email: Email) => Promise<void> {
  const { SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, EMAIL_FROM } = process.env
  if (!SMTP_HOST || !SMTP_USER || !SMTP_PASSWORD || !EMAIL_FROM) {
    throw new Error('SMTP_HOST, SMTP_USER, SMTP_PASSWORD and EMAIL_FROM are required')
  }
  const port = Number(SMTP_PORT || 465)
  const transport = nodemailer.createTransport({
    host: SMTP_HOST,
    port,
    secure: port === 465,
    requireTLS: true,
    auth: { user: SMTP_USER, pass: SMTP_PASSWORD },
    // Below the 15 s after which the browser gives up (lib/auth.ts).
    connectionTimeout: 8_000,
    greetingTimeout: 8_000,
    socketTimeout: 10_000,
  })
  return async (email) => {
    await transport.sendMail({ from: EMAIL_FROM, ...email })
  }
}

function build() {
  const { DATABASE_URL_WEB, BETTER_AUTH_SECRET } = process.env
  if (!DATABASE_URL_WEB || !BETTER_AUTH_SECRET) {
    throw new Error('DATABASE_URL_WEB and BETTER_AUTH_SECRET are required')
  }
  const pool = new Pool({
    connectionString: DATABASE_URL_WEB,
    max: 3,
    connectionTimeoutMillis: 10_000,
    // Vercel freezes an instance between requests, and Neon closes what stays idle:
    // give connections back almost at once rather than find them dead later.
    idleTimeoutMillis: 500,
  })
  // Without a listener, a connection lost while idle would crash the process.
  pool.on('error', (err) => console.error('idle database connection lost:', err.message))
  return createAuth({
    pool,
    secret: BETTER_AUTH_SECRET,
    ...authOrigins(process.env),
    sendEmail: (email) => mailer()(email),
  })
}

let auth: ReturnType<typeof build> | undefined

async function handle(request: Request): Promise<Response> {
  const early = answerEarly(request)
  if (early) return early
  try {
    auth ??= build()
  } catch (err) {
    console.error('sign-in is not configured:', err instanceof Error ? err.message : err)
    return Response.json({ detail: 'Sign-in is not available' }, { status: 503 })
  }
  // Not passed to Better Auth: it opens a database connection for every request, and a
  // monitor calling every few minutes would keep Neon awake.
  if (new URL(request.url).pathname === '/api/auth/ok') {
    return Response.json({ status: 'ok' }, { headers: { 'Cache-Control': 'no-store' } })
  }
  // The limits per address need the real one: without it, everybody would share a limit.
  if (process.env.VERCEL && !request.headers.get('x-real-ip')) {
    return Response.json({ detail: 'Cannot determine client address' }, { status: 503 })
  }
  return auth.handler(request)
}

export { handle as GET, handle as POST }
