import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  createRateAlertsHandler,
  type ActiveRateAlert,
  type RateAlertsDeps,
} from './handler.ts'

const NOW_MS = Date.parse('2026-12-26T12:00:00.000Z')
const SILENT_LOGGER = { error: () => {} }

function makeReq(secret?: string): Request {
  const headers: Record<string, string> = {}
  if (secret !== undefined) headers['x-cron-secret'] = secret
  return new Request('https://example.supabase.co/functions/v1/rate-alerts', {
    method: 'POST',
    headers,
  })
}

function makeDeps(overrides: Partial<RateAlertsDeps> = {}): RateAlertsDeps {
  return {
    cronSecret: 'top-secret',
    cooldownDays: 7,
    fetchRate: async () => 30_000, // 3.00%
    sendEmail: async () => true,
    listActiveAlerts: async () => ({ data: [], error: null }),
    getUserEmail: async () => 'user@example.com',
    markNotified: async () => null,
    now: () => NOW_MS,
    logger: SILENT_LOGGER,
    ...overrides,
  }
}

describe('createRateAlertsHandler', () => {
  it('rejects missing, wrong, or unconfigured CRON_SECRET with 401', async () => {
    const handler = createRateAlertsHandler(makeDeps())
    assert.equal((await handler(makeReq())).status, 401)
    assert.equal((await handler(makeReq('wrong'))).status, 401)

    const unconfigured = createRateAlertsHandler(makeDeps({ cronSecret: '' }))
    assert.equal((await unconfigured(makeReq(''))).status, 401)
  })

  it('returns generic 500 without leaking raw DB error messages', async () => {
    const handler = createRateAlertsHandler(
      makeDeps({
        listActiveAlerts: async () => ({
          data: null,
          error: { message: 'relation "rate_alerts" secret detail' },
        }),
      }),
    )
    const res = await handler(makeReq('top-secret'))
    assert.equal(res.status, 500)
    assert.deepEqual(await res.json(), { error: 'Internal server error' })
  })

  it('returns zero counts when no active alerts exist', async () => {
    const handler = createRateAlertsHandler(makeDeps())
    const res = await handler(makeReq('top-secret'))
    assert.equal(res.status, 200)
    assert.deepEqual(await res.json(), { triggered: 0, checked: 0 })
  })

  it('triggers matching alert, sends email, and records last_notified_at', async () => {
    const notified: Array<[string, string]> = []
    const alert: ActiveRateAlert = {
      id: 'alert-1',
      user_id: 'user-1',
      country: 'FR',
      target_rate: '0.035',
      last_notified_at: null,
    }
    const handler = createRateAlertsHandler(
      makeDeps({
        listActiveAlerts: async () => ({ data: [alert], error: null }),
        markNotified: async (id, iso) => {
          notified.push([id, iso])
          return null
        },
      }),
    )

    const res = await handler(makeReq('top-secret'))
    assert.equal(res.status, 200)
    assert.deepEqual(await res.json(), { triggered: 1, checked: 1 })
    assert.deepEqual(notified, [['alert-1', '2026-12-26T12:00:00.000Z']])
  })

  it('does not record cooldown when sendEmail returns false (Resend unconfigured)', async () => {
    const notified: string[] = []
    const alert: ActiveRateAlert = {
      id: 'alert-1',
      user_id: 'user-1',
      country: 'FR',
      target_rate: '0.035',
      last_notified_at: null,
    }
    const handler = createRateAlertsHandler(
      makeDeps({
        listActiveAlerts: async () => ({ data: [alert], error: null }),
        sendEmail: async () => false,
        markNotified: async (id) => {
          notified.push(id)
          return null
        },
      }),
    )

    const res = await handler(makeReq('top-secret'))
    assert.equal(res.status, 200)
    assert.deepEqual(await res.json(), { triggered: 0, checked: 1 })
    assert.deepEqual(notified, [])
  })

  it('isolates per-alert failures so a bad send does not abort the batch', async () => {
    const notified: string[] = []
    const alerts: ActiveRateAlert[] = [
      { id: 'alert-bad', user_id: 'user-1', country: 'FR', target_rate: '0.035', last_notified_at: null },
      { id: 'alert-good', user_id: 'user-2', country: 'FR', target_rate: '0.035', last_notified_at: null },
    ]
    const handler = createRateAlertsHandler(
      makeDeps({
        listActiveAlerts: async () => ({ data: alerts, error: null }),
        getUserEmail: async (uid) => `${uid}@example.com`,
        sendEmail: async (to) => {
          if (to === 'user-1@example.com') throw new Error('Resend 502')
          return true
        },
        markNotified: async (id) => {
          notified.push(id)
          return null
        },
      }),
    )

    const res = await handler(makeReq('top-secret'))
    assert.equal(res.status, 200)
    assert.deepEqual(await res.json(), { triggered: 1, checked: 2 })
    assert.deepEqual(notified, ['alert-good'])
  })

  it('skips alerts within cooldown without looking up user email or sending', async () => {
    let emailLookups = 0
    let emailsSent = 0
    const alert: ActiveRateAlert = {
      id: 'alert-recent',
      user_id: 'user-1',
      country: 'FR',
      target_rate: '0.035',
      last_notified_at: '2026-12-25T12:00:00.000Z',
    }
    const handler = createRateAlertsHandler(
      makeDeps({
        listActiveAlerts: async () => ({ data: [alert], error: null }),
        getUserEmail: async () => {
          emailLookups++
          return 'user@example.com'
        },
        sendEmail: async () => {
          emailsSent++
          return true
        },
      }),
    )

    const res = await handler(makeReq('top-secret'))
    assert.deepEqual(await res.json(), { triggered: 0, checked: 1 })
    assert.equal(emailLookups, 0)
    assert.equal(emailsSent, 0)
  })

  it('deduplicates country rate fetches and per-user email lookups across alerts', async () => {
    let rateFetches = 0
    let emailLookups = 0
    const alerts: ActiveRateAlert[] = [
      { id: 'a1', user_id: 'user-1', country: 'FR', target_rate: '0.035', last_notified_at: null },
      { id: 'a2', user_id: 'user-1', country: 'FR', target_rate: '0.032', last_notified_at: null },
    ]
    const handler = createRateAlertsHandler(
      makeDeps({
        listActiveAlerts: async () => ({ data: alerts, error: null }),
        fetchRate: async () => {
          rateFetches++
          return 30_000
        },
        getUserEmail: async () => {
          emailLookups++
          return 'user-1@example.com'
        },
      }),
    )

    const res = await handler(makeReq('top-secret'))
    assert.deepEqual(await res.json(), { triggered: 2, checked: 2 })
    assert.equal(rateFetches, 1)
    assert.equal(emailLookups, 1)
  })
})
