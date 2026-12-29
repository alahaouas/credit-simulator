// The sign-in server against a real Postgres, with the schema and the restricted role of
// db/migrations. TEST_DATABASE_URL points at a server where databases can be created;
// without it these tests are skipped locally and fail in CI.
import assert from 'node:assert/strict'
import { randomBytes } from 'node:crypto'
import { readdirSync, readFileSync } from 'node:fs'
import { after, before, beforeEach, describe, it } from 'node:test'
import { getMigrations } from 'better-auth/db/migration'
import { Pool } from 'pg'
import { answerEarly, authOrigins, createAuth } from './auth-server.ts'
import type { Email } from './magicLinkEmail.ts'

const ORIGIN = 'https://simulator.example'
const MIGRATIONS = new URL('../../db/migrations/', import.meta.url)
const serverUrl = process.env.TEST_DATABASE_URL

if (!serverUrl && process.env.CI) throw new Error('TEST_DATABASE_URL must be set in CI')

describe('sign-in server', { skip: serverUrl ? false : 'TEST_DATABASE_URL is not set' }, () => {
  const name = `auth_test_${randomBytes(8).toString('hex')}`
  let admin: Pool
  let owner: Pool
  let web: Pool
  let auth: ReturnType<typeof createAuth>
  let sent: Email[] = []

  before(async () => {
    admin = new Pool({ connectionString: serverUrl, max: 1 })
    await admin.query(`create database ${name}`)
    const url = new URL(serverUrl!)
    url.pathname = `/${name}`
    owner = new Pool({ connectionString: url.href, max: 1 })
    for (const file of readdirSync(MIGRATIONS).sort()) {
      await owner.query(readFileSync(new URL(file, MIGRATIONS), 'utf8'))
    }
    web = new Pool({ connectionString: url.href, options: '-c role=credit_web' })
    auth = createAuth({
      pool: web,
      secret: 'test-secret-test-secret-test-secret',
      baseURL: ORIGIN,
      sendEmail: async (email) => { sent.push(email) },
    })
  })

  after(async () => {
    // end() resolves just before the connections are closed, so the forced drop can
    // still cut one. Without a listener that error would fail the whole file.
    for (const pool of [web, owner]) pool?.on('error', () => {})
    await web?.end()
    await owner?.end()
    await admin.query(`drop database ${name} with (force)`)
    await admin.end()
  })

  beforeEach(async () => {
    sent = []
    await owner.query('delete from "rateLimit"')
    await owner.query('delete from "verification"')
  })

  function call(method: string, path: string, init: { body?: unknown; cookie?: string; ip?: string } = {}) {
    return auth.handler(new Request(path.startsWith('http') ? path : `${ORIGIN}/api/auth/${path}`, {
      method,
      headers: {
        origin: ORIGIN,
        'x-real-ip': init.ip ?? '203.0.113.1',
        ...(init.body ? { 'content-type': 'application/json' } : {}),
        ...(init.cookie ? { cookie: init.cookie } : {}),
      },
      body: init.body ? JSON.stringify(init.body) : undefined,
    }))
  }

  function requestLink(email: string, extra: Record<string, unknown> = {}, ip?: string) {
    return call('POST', 'sign-in/magic-link', {
      body: { email, callbackURL: '/history', errorCallbackURL: '/auth?next=%2Fhistory', ...extra },
      ip,
    })
  }

  const linkIn = (email: Email) => email.text.match(/https:\S+/)![0]

  async function signIn(email: string): Promise<string> {
    assert.equal((await requestLink(email)).status, 200)
    const res = await call('GET', linkIn(sent.at(-1)!))
    assert.equal(res.headers.get('location'), `${ORIGIN}/history`)
    return res.headers.getSetCookie().map(cookie => cookie.split(';')[0]).join('; ')
  }

  async function tokenClaims(cookie: string) {
    const { token } = await (await call('GET', 'token', { cookie })).json() as { token: string }
    return JSON.parse(Buffer.from(token.split('.')[1], 'base64url').toString())
  }

  it('has the schema that this version of Better Auth expects', async () => {
    // As the owner: the restricted role does not see every column in the catalogue.
    const { toBeCreated, toBeAdded } = await getMigrations({ ...auth.options, database: owner })
    assert.deepEqual({ toBeCreated, toBeAdded }, { toBeCreated: [], toBeAdded: [] })
  })

  it('signs in with an emailed link that works once', async () => {
    const cookie = await signIn('first@example.com')
    assert.match(cookie, /^__Secure-/)
    const again = await call('GET', linkIn(sent[0]))
    assert.equal(again.headers.get('location'), `${ORIGIN}/auth?next=%2Fhistory&error=INVALID_TOKEN`)
    assert.deepEqual(again.headers.getSetCookie(), [])
  })

  it('does not store the link token itself', async () => {
    await requestLink('stored@example.com')
    const token = new URL(linkIn(sent[0])).searchParams.get('token')!
    const { rows } = await owner.query('select "identifier", "value" from "verification"')
    assert.equal(rows.length, 1)
    assert.ok(!JSON.stringify(rows).includes(token))
  })

  it('refuses an expired link', async () => {
    await requestLink('late@example.com')
    await owner.query(`update "verification" set "expiresAt" = now() - interval '1 minute'`)
    const res = await call('GET', linkIn(sent[0]))
    assert.match(res.headers.get('location')!, /error=INVALID_TOKEN/)
  })

  it('keeps the id of a user imported from the previous system', async () => {
    const id = '0a0a0a0a-1111-4222-8333-444455556666'
    await owner.query(
      `insert into "user" ("id", "name", "email", "emailVerified") values ($1, '', 'kept@example.com', true)`,
      [id],
    )
    assert.equal((await tokenClaims(await signIn('Kept@Example.com'))).sub, id)
  })

  it('issues 15-minute tokens that contain nothing but the user id', async () => {
    const claims = await tokenClaims(await signIn('claims@example.com'))
    assert.deepEqual(Object.keys(claims).sort(), ['aud', 'exp', 'iat', 'iss', 'sub'])
    assert.equal(claims.exp - claims.iat, 900)
    assert.equal(claims.iss, 'credit-simulator')
    assert.equal(claims.aud, 'credit-simulator-api')
  })

  it('ends the session on the server when signing out', async () => {
    const cookie = await signIn('leaving@example.com')
    assert.equal((await call('POST', 'sign-out', { body: {}, cookie })).status, 200)
    assert.equal((await call('GET', 'token', { cookie })).status, 401)
  })

  it('refuses to redirect to another site', async () => {
    for (const field of ['callbackURL', 'errorCallbackURL', 'newUserCallbackURL']) {
      const res = await requestLink('x@example.com', { [field]: 'https://evil.example/' })
      assert.equal(res.status, 403, field)
    }
    assert.equal(sent.length, 0)
  })

  it('limits the links requested by one address', async () => {
    const statuses = []
    for (let i = 0; i < 6; i++) statuses.push((await requestLink(`user${i}@example.com`)).status)
    assert.deepEqual(statuses, [200, 200, 200, 200, 200, 429])
  })

  it('limits the links sent to one mailbox, whoever asks and however it is written', async () => {
    const statuses = []
    for (let i = 0; i < 6; i++) {
      const email = i % 2 ? 'victim@example.com' : 'Victim@Example.com'
      statuses.push((await requestLink(email, { name: `n${i}` }, `203.0.113.${10 + i}`)).status)
    }
    assert.deepEqual(statuses, [200, 200, 200, 200, 200, 429])
    assert.equal(sent.length, 5)
  })

  it('writes the email in the language of the page', async () => {
    await requestLink('fr@example.com', { metadata: { locale: 'fr' } })
    await requestLink('en@example.com', { metadata: { locale: '<b>' } })
    assert.deepEqual(sent.map(email => email.subject), ['Votre lien de connexion', 'Your sign-in link'])
    assert.ok(!sent[1].html.includes('<b>'))
  })
})

describe('answerEarly', () => {
  const answer = (method: string, path: string, cookie?: string) =>
    answerEarly(new Request(`${ORIGIN}/api/auth/${path}`, { method, headers: cookie ? { cookie } : {} }))?.status

  it('lets only the endpoints of the site through', () => {
    assert.equal(answer('POST', 'sign-in/magic-link'), undefined)
    assert.equal(answer('GET', 'magic-link/verify?token=x'), undefined)
    assert.equal(answer('POST', 'sign-out'), undefined)
    assert.equal(answer('GET', 'ok'), undefined)
    assert.equal(answer('POST', 'token'), 404)
    assert.equal(answer('POST', 'sign-up/email'), 404)
    assert.equal(answer('GET', 'token/'), 404)
    assert.equal(answer('GET', 'get-session'), 404)
  })

  it('answers a visitor without a session, who needs neither Better Auth nor the database', () => {
    assert.equal(answer('GET', 'token'), 401)
    assert.equal(answer('GET', 'token', 'other=1'), 401)
    assert.equal(answer('GET', 'token', '__Secure-better-auth.session_token=x'), undefined)
    assert.equal(answer('GET', 'token', 'better-auth.session_token=x'), undefined)
  })
})

describe('authOrigins', () => {
  const vercel = {
    VERCEL: '1',
    VERCEL_PROJECT_PRODUCTION_URL: 'site.example',
    VERCEL_BRANCH_URL: 'branch.example',
    VERCEL_URL: 'deploy.example',
  }

  it('uses the production domain only in production', () => {
    assert.equal(authOrigins({ ...vercel, VERCEL_ENV: 'production' }).baseURL, 'https://site.example')
    assert.deepEqual(authOrigins({ ...vercel, VERCEL_ENV: 'preview' }), {
      baseURL: 'https://branch.example',
      trustedOrigins: ['https://deploy.example'],
    })
  })

  it('prefers BETTER_AUTH_URL, and falls back to localhost off Vercel only', () => {
    assert.equal(authOrigins({ ...vercel, BETTER_AUTH_URL: 'https://own.example/x' }).baseURL, 'https://own.example')
    assert.equal(authOrigins({}).baseURL, 'http://localhost:3000')
    assert.throws(() => authOrigins({ VERCEL: '1' }), /BETTER_AUTH_URL/)
  })
})
