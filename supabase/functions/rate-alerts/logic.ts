/**
 * Pure, runtime-agnostic helpers for the rate-alerts Supabase Edge Function.
 *
 * Kept free of Deno-only APIs so the exact same module runs inside Deno Deploy
 * (supabase/functions/rate-alerts/index.ts) and under `node --test` in CI.
 */

/** Constant-time string equality check over UTF-8 bytes. */
export function timingSafeEqualStr(a: string, b: string): boolean {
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
export function parseFractionToMicros(raw: string): number | null {
  const trimmed = raw.trim()
  if (!/^\d+(\.\d+)?$/.test(trimmed)) return null
  const [whole, frac = ''] = trimmed.split('.')
  const padded = (frac + '000000').slice(0, 6)
  const val = Number(whole) * 1_000_000 + Number(padded)
  return Number.isSafeInteger(val) ? val : null
}

/** Parse a percentage string (e.g. "3.52") into integer micro-units (35_200). */
export function parsePercentToMicros(raw: string): number | null {
  const trimmed = raw.trim()
  if (!/^\d+(\.\d+)?$/.test(trimmed)) return null
  const [whole, frac = ''] = trimmed.split('.')
  const padded = (frac + '0000').slice(0, 4)
  const val = Number(whole) * 10_000 + Number(padded)
  return Number.isSafeInteger(val) ? val : null
}

export function formatMicrosAsPercent(micros: number): string {
  return (micros / 10_000).toFixed(2)
}

// Runs are a day apart but never to the second: without slack, a run that starts
// slightly early would skip an alert whose cooldown is about to end for another day.
export const COOLDOWN_TOLERANCE_MS = 60 * 60 * 1000

/**
 * Return true if an alert was already notified within the cooldown window.
 * Unparseable or null timestamps are treated as not in cooldown (fail-open to notify).
 */
export function isWithinCooldown(
  lastNotifiedAt: string | null | undefined,
  nowMs: number,
  cooldownDays: number,
  toleranceMs = COOLDOWN_TOLERANCE_MS,
): boolean {
  if (!lastNotifiedAt) return false
  const lastMs = Date.parse(lastNotifiedAt)
  if (!Number.isFinite(lastMs)) return false
  const cooldownMs = Math.max(1, cooldownDays) * 24 * 60 * 60 * 1000 - toleranceMs
  return nowMs - lastMs < cooldownMs
}

/** Parse the latest non-empty IUMBV42 value from a Bank of England CSV body. */
export function parseBoeCsvLatest(csvText: string): number {
  const lines = csvText.trim().split('\n')
  if (lines.length < 2) throw new Error('No BoE data returned')
  const header = lines[0].split(',').map((h: string) => h.trim())
  const rateCol = header.indexOf('IUMBV42')
  if (rateCol < 0) throw new Error('IUMBV42 column not found in BoE CSV')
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
