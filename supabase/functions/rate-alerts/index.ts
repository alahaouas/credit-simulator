/**
 * C5 — Rate alert cron worker (Supabase Edge Function / Deno).
 *
 * Invoked daily by pg_cron (see setup instructions in docs/web-interface-plan.md).
 * For each active alert it:
 *   1. Fetches the current average rate for the country.
 *   2. If current rate ≤ target rate, emails the user via Resend.
 *   3. If the email was sent, updates last_notified_at on the alert row, which
 *      silences that alert for ALERT_COOLDOWN_DAYS (default 7).
 *
 * Required env vars (set in Supabase Dashboard → Edge Functions → Secrets):
 *   RESEND_API_KEY   — Resend API key for transactional email
 *   FRED_API_KEY     — FRED API key (required for US rate fetch only)
 *   RESEND_FROM      — Sender address, e.g. "alerts@yourdomain.com"
 *   CRON_SECRET      — Shared secret; the pg_cron job must send it as the
 *                      `x-cron-secret` header. Requests without a matching
 *                      header are rejected with 401. This function is
 *                      reachable by anyone holding the public anon key, so
 *                      without this check it can be invoked repeatedly to
 *                      spam users with emails and hammer upstream rate APIs.
 */

import { createClient } from 'https://esm.sh/@supabase/supabase-js@2.121.0'

const SUPABASE_URL = Deno.env.get('SUPABASE_URL')!
const SUPABASE_SERVICE_ROLE_KEY = Deno.env.get('SUPABASE_SERVICE_ROLE_KEY')!
const RESEND_API_KEY = Deno.env.get('RESEND_API_KEY') ?? ''
const FRED_API_KEY = Deno.env.get('FRED_API_KEY') ?? ''
const RESEND_FROM = Deno.env.get('RESEND_FROM') ?? 'alerts@creditsimulator.app'
const CRON_SECRET = Deno.env.get('CRON_SECRET') ?? ''
const ALERT_COOLDOWN_DAYS = Math.max(1, Number.parseInt(Deno.env.get('ALERT_COOLDOWN_DAYS') ?? '7', 10) || 7)
const FETCH_TIMEOUT_MS = 10_000
// Runs are a day apart but never to the second: without slack, a run that starts
// slightly early would skip an alert whose cooldown is about to end for another day.
const COOLDOWN_TOLERANCE_MS = 60 * 60 * 1000

const ECB_COUNTRIES = new Set(['FR', 'DE', 'ES', 'IT', 'PT'])

/** Constant-time string equality check over UTF-8 bytes. */
function timingSafeEqualStr(a: string, b: string): boolean {
  const enc = new TextEncoder()
  const bufA = enc.encode(a)
  const bufB = enc.encode(b)
  const len = Math.max(bufA.length, bufB.length)
  let diff = bufA.length ^ bufB.length
  for (let i = 0; i < len; i++) {
    diff |= (bufA[i] ?? 0) ^ (bufB[i] ?? 0)
  }
  return diff === 0
}

/**
 * Parse a decimal-fraction rate string (e.g. "0.035") into integer micro-units
 * (1e6 = 100%, 35_000 = 3.5%) to avoid IEEE-754 threshold drift.
 */
function parseFractionToMicros(raw: string): number | null {
  const trimmed = raw.trim()
  if (!/^\d+(\.\d+)?$/.test(trimmed)) return null
  const [whole, frac = ''] = trimmed.split('.')
  const padded = (frac + '000000').slice(0, 6)
  const val = Number(whole) * 1_000_000 + Number(padded)
  return Number.isSafeInteger(val) ? val : null
}

/** Parse a percentage string (e.g. "3.52") into integer micro-units (35_200). */
function parsePercentToMicros(raw: string): number | null {
  const trimmed = raw.trim()
  if (!/^\d+(\.\d+)?$/.test(trimmed)) return null
  const [whole, frac = ''] = trimmed.split('.')
  const padded = (frac + '0000').slice(0, 4)
  const val = Number(whole) * 10_000 + Number(padded)
  return Number.isSafeInteger(val) ? val : null
}

function formatMicrosAsPercent(micros: number): string {
  return (micros / 10_000).toFixed(2)
}

// ---------------------------------------------------------------------------
// Rate fetchers (mirrors Python fetcher.py logic)
// ---------------------------------------------------------------------------

async function fetchEcbRate(country: string): Promise<number> {
  const url =
    `https://data.ecb.europa.eu/api/v1/data/MIR/` +
    `M.${country}.B.A2C.F.R.A.2250.EUR.N?lastNObservations=1&format=jsondata`
  const res = await fetch(url, { signal: AbortSignal.timeout(FETCH_TIMEOUT_MS) })
  if (!res.ok) throw new Error(`ECB API error ${res.status} for ${country}`)
  const data = await res.json()
  const series = data.dataSets[0].series
  const seriesKey = Object.keys(series)[0]
  const observations = series[seriesKey].observations
  const obsKey = Object.keys(observations)[0]
  const value = observations[obsKey][0]
  if (value === null || value === undefined) throw new Error(`ECB returned null for ${country}`)
  const micros = parsePercentToMicros(String(value))
  if (micros === null) throw new Error(`Invalid ECB rate value for ${country}`)
  return micros
}

async function fetchBoeRate(): Promise<number> {
  const url =
    'https://www.bankofengland.co.uk/boeapps/database/_iadb-FromShowColumns.asp' +
    '?csv.x=yes&Datefrom=01/Jan/2024&Dateto=now&SeriesCodes=IUMTLMV&CSVF=TT&UsingCodes=Y'
  const res = await fetch(url, { signal: AbortSignal.timeout(FETCH_TIMEOUT_MS) })
  if (!res.ok) throw new Error(`BoE API error ${res.status}`)
  const text = await res.text()
  const lines = text.trim().split('\n')
  if (lines.length < 2) throw new Error('No BoE data returned')
  const header = lines[0].split(',').map((h: string) => h.trim())
  const rateCol = header.indexOf('IUMTLMV')
  if (rateCol < 0) throw new Error('IUMTLMV column not found in BoE CSV')
  let lastValue: string | null = null
  for (let i = 1; i < lines.length; i++) {
    const parts = lines[i].split(',')
    if (parts.length > rateCol && parts[rateCol].trim()) {
      lastValue = parts[rateCol].trim()
    }
  }
  if (!lastValue) throw new Error('No rate data in BoE response')
  const micros = parsePercentToMicros(lastValue)
  if (micros === null) throw new Error('Invalid BoE rate value')
  return micros
}

async function fetchFredRate(): Promise<number> {
  if (!FRED_API_KEY) throw new Error('FRED_API_KEY not configured')
  const url =
    `https://api.stlouisfed.org/fred/series/observations` +
    `?series_id=MORTGAGE30US&api_key=${encodeURIComponent(FRED_API_KEY)}&file_type=json&sort_order=desc&limit=1`
  const res = await fetch(url, { signal: AbortSignal.timeout(FETCH_TIMEOUT_MS) })
  if (!res.ok) throw new Error(`FRED API error ${res.status}`)
  const data = await res.json()
  const value = data.observations?.[0]?.value
  if (!value || value === '.') throw new Error('FRED returned no data')
  const micros = parsePercentToMicros(String(value))
  if (micros === null) throw new Error('Invalid FRED rate value')
  return micros
}

async function fetchRate(country: string): Promise<number | null> {
  try {
    if (ECB_COUNTRIES.has(country)) return await fetchEcbRate(country)
    if (country === 'GB') return await fetchBoeRate()
    if (country === 'US') return await fetchFredRate()
    return null // BE and any future countries without an online source
  } catch (err) {
    console.error(`Rate fetch failed for ${country}:`, err instanceof Error ? err.message : 'unknown error')
    return null
  }
}

// ---------------------------------------------------------------------------
// Email via Resend
// ---------------------------------------------------------------------------

/** Returns false when no email was sent because Resend is not configured. */
async function sendEmail(
  to: string,
  country: string,
  targetMicros: number,
  currentMicros: number,
): Promise<boolean> {
  if (!RESEND_API_KEY) {
    console.warn('RESEND_API_KEY not set — skipping email to', to)
    return false
  }
  const targetPct = formatMicrosAsPercent(targetMicros)
  const currentPct = formatMicrosAsPercent(currentMicros)
  const res = await fetch('https://api.resend.com/emails', {
    method: 'POST',
    signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${RESEND_API_KEY}`,
    },
    body: JSON.stringify({
      from: RESEND_FROM,
      to: [to],
      subject: `Rate alert: ${country} mortgage rate is now ${currentPct}%`,
      text: [
        `Your rate alert for ${country} has been triggered.`,
        '',
        `Current rate : ${currentPct}%`,
        `Your target  : ${targetPct}%`,
        '',
        'Log in to Credit Simulator to run a new simulation with the updated rate.',
      ].join('\n'),
    }),
  })
  if (!res.ok) {
    throw new Error(`Resend API error ${res.status}: ${await res.text()}`)
  }
  return true
}

// ---------------------------------------------------------------------------
// Handler
// ---------------------------------------------------------------------------

Deno.serve(async (req: Request) => {
  // Fail closed: if CRON_SECRET isn't configured, reject every request
  // rather than silently allowing unauthenticated invocations through.
  const providedSecret = req.headers.get('x-cron-secret') ?? ''
  if (!CRON_SECRET || !timingSafeEqualStr(providedSecret, CRON_SECRET)) {
    return new Response(JSON.stringify({ error: 'Unauthorized' }), {
      status: 401,
      headers: { 'Content-Type': 'application/json' },
    })
  }

  const supabase = createClient(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)

  const { data: alerts, error } = await supabase
    .from('rate_alerts')
    .select('id, user_id, country, target_rate, last_notified_at')
    .eq('active', true)

  if (error) {
    console.error('Failed to query rate_alerts:', error.message)
    return new Response(JSON.stringify({ error: 'Internal server error' }), {
      status: 500,
      headers: { 'Content-Type': 'application/json' },
    })
  }

  if (!alerts || alerts.length === 0) {
    return new Response(JSON.stringify({ triggered: 0, checked: 0 }), {
      headers: { 'Content-Type': 'application/json' },
    })
  }

  // Fetch each unique country's rate once
  const countries = [...new Set(alerts.map((a: { country: string }) => a.country))]
  const rates: Record<string, number | null> = {}
  for (const country of countries) {
    rates[country] = await fetchRate(country)
  }

  const cooldownMs = ALERT_COOLDOWN_DAYS * 24 * 60 * 60 * 1000 - COOLDOWN_TOLERANCE_MS
  const nowMs = Date.now()
  const emailCache = new Map<string, string | null>()

  let triggered = 0
  for (const alert of alerts) {
    try {
      // Respect notification cooldown so a triggered alert does not spam daily.
      if (alert.last_notified_at) {
        const lastMs = Date.parse(alert.last_notified_at)
        if (Number.isFinite(lastMs) && nowMs - lastMs < cooldownMs) {
          continue
        }
      }

      const currentMicros = rates[alert.country]
      if (currentMicros === null || currentMicros === undefined) continue

      const targetMicros = parseFractionToMicros(String(alert.target_rate))
      if (targetMicros === null) {
        console.error(`Invalid target_rate for alert ${alert.id}: ${alert.target_rate}`)
        continue
      }
      if (currentMicros > targetMicros) continue

      let email = emailCache.get(alert.user_id)
      if (email === undefined) {
        const { data: { user } } = await supabase.auth.admin.getUserById(alert.user_id)
        email = user?.email ?? null
        emailCache.set(alert.user_id, email)
      }
      if (!email) continue

      const sent = await sendEmail(email, alert.country, targetMicros, currentMicros)
      // No email, no cooldown: the alert must still fire once Resend is configured.
      if (!sent) continue

      const { error: updateError } = await supabase
        .from('rate_alerts')
        .update({ last_notified_at: new Date(nowMs).toISOString() })
        .eq('id', alert.id)
      if (updateError) {
        console.error(`Failed to update last_notified_at for alert ${alert.id}:`, updateError.message)
      }

      triggered++
    } catch (err) {
      // Isolate failures per-alert so one bad send doesn't abort the batch.
      console.error(`Failed to process alert ${alert.id}:`, err)
    }
  }

  return new Response(JSON.stringify({ triggered, checked: alerts.length }), {
    headers: { 'Content-Type': 'application/json' },
  })
})
