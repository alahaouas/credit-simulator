/**
 * Pure, dependency-injected request handler for the rate-alerts Edge Function.
 *
 * Kept free of Deno-only globals so the exact same handler runs inside
 * Deno.serve (supabase/functions/rate-alerts/index.ts) and under `node --test`.
 */

import {
  COOLDOWN_TOLERANCE_MS,
  isWithinCooldown,
  parseFractionToMicros,
  timingSafeEqualStr,
} from './logic.ts'

export interface ActiveRateAlert {
  id: string
  user_id: string
  country: string
  target_rate: string
  last_notified_at: string | null
}

export interface RateAlertsDeps {
  cronSecret: string
  cooldownDays: number
  fetchRate: (country: string) => Promise<number | null>
  sendEmail: (
    to: string,
    country: string,
    targetMicros: number,
    currentMicros: number,
  ) => Promise<boolean>
  listActiveAlerts: () => Promise<{ data: ActiveRateAlert[] | null; error: { message: string } | null }>
  /** Resolves to null when the user has no email; rejects when the lookup fails. */
  getUserEmail: (userId: string) => Promise<string | null>
  markNotified: (alertId: string, notifiedAtIso: string) => Promise<{ message: string } | null>
  now?: () => number
  logger?: Pick<Console, 'error'>
}

const JSON_HEADERS = { 'Content-Type': 'application/json' }

export function createRateAlertsHandler(deps: RateAlertsDeps): (req: Request) => Promise<Response> {
  const now = deps.now ?? (() => Date.now())
  const logger = deps.logger ?? console

  return async (req: Request): Promise<Response> => {
    // Fail closed: if CRON_SECRET isn't configured, reject every request
    // rather than silently allowing unauthenticated invocations through.
    const providedSecret = req.headers.get('x-cron-secret') ?? ''
    if (!deps.cronSecret || !timingSafeEqualStr(providedSecret, deps.cronSecret)) {
      return new Response(JSON.stringify({ error: 'Unauthorized' }), {
        status: 401,
        headers: JSON_HEADERS,
      })
    }

    const { data: alerts, error } = await deps.listActiveAlerts()
    if (error) {
      logger.error('Failed to query rate_alerts:', error.message)
      return new Response(JSON.stringify({ error: 'Internal server error' }), {
        status: 500,
        headers: JSON_HEADERS,
      })
    }

    if (!alerts || alerts.length === 0) {
      return new Response(JSON.stringify({ triggered: 0, checked: 0 }), {
        headers: JSON_HEADERS,
      })
    }

    // Fetch each unique country's rate once, in parallel: one after another, five slow
    // ECB answers could exceed the function's time limit.
    const countries = [...new Set(alerts.map((a) => a.country))]
    const rates: Record<string, number | null> = Object.fromEntries(
      await Promise.all(
        countries.map(async (c) => {
          try {
            return [c, await deps.fetchRate(c)] as const
          } catch (err) {
            logger.error(`Failed to fetch rate for ${c}:`, err)
            return [c, null] as const
          }
        }),
      ),
    )

    const nowMs = now()
    const notifiedAtIso = new Date(nowMs).toISOString()
    const emailCache = new Map<string, string | null>()

    let triggered = 0
    for (const alert of alerts) {
      try {
        // Respect notification cooldown so a triggered alert does not spam daily.
        if (isWithinCooldown(alert.last_notified_at, nowMs, deps.cooldownDays, COOLDOWN_TOLERANCE_MS)) {
          continue
        }

        const currentMicros = rates[alert.country]
        if (currentMicros === null || currentMicros === undefined) continue

        const targetMicros = parseFractionToMicros(String(alert.target_rate))
        if (targetMicros === null) {
          logger.error(`Invalid target_rate for alert ${alert.id}: ${alert.target_rate}`)
          continue
        }
        if (currentMicros > targetMicros) continue

        let email = emailCache.get(alert.user_id)
        if (email === undefined) {
          email = await deps.getUserEmail(alert.user_id)
          emailCache.set(alert.user_id, email)
        }
        if (!email) continue

        const sent = await deps.sendEmail(email, alert.country, targetMicros, currentMicros)
        // No email, no cooldown: the alert must still fire once Resend is configured.
        if (!sent) continue

        const updateError = await deps.markNotified(alert.id, notifiedAtIso)
        if (updateError) {
          logger.error(`Failed to update last_notified_at for alert ${alert.id}:`, updateError.message)
        }

        triggered++
      } catch (err) {
        // Isolate failures per-alert so one bad send doesn't abort the batch.
        logger.error(`Failed to process alert ${alert.id}:`, err)
      }
    }

    return new Response(JSON.stringify({ triggered, checked: alerts.length }), {
      headers: JSON_HEADERS,
    })
  }
}
