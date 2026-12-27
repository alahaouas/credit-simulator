import { getPreferences, type UserPreferences } from '@/lib/api'
import { getOptionalAccessToken } from '@/lib/auth'

export const PREFS_STORAGE_KEY = 'credit_simulator_prefs'

export function readCachedPreferences(): UserPreferences | null {
  if (typeof window === 'undefined') return null
  const raw = window.localStorage.getItem(PREFS_STORAGE_KEY)
  if (!raw) return null
  try {
    const parsed = JSON.parse(raw) as Partial<UserPreferences>
    if (
      typeof parsed.default_country === 'string' &&
      typeof parsed.default_optimization_preference === 'string' &&
      (parsed.currency_display === 'symbol' || parsed.currency_display === 'code')
    ) {
      return parsed as UserPreferences
    }
  } catch {
    // ignore malformed storage
  }
  return null
}

export function cachePreferences(prefs: UserPreferences): void {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify(prefs))
  } catch {
    // ignore storage quota errors
  }
}

export function clearCachedPreferences(): void {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.removeItem(PREFS_STORAGE_KEY)
  } catch {
    // ignore
  }
}

/**
 * Preferences of the signed-in user, else the ones cached in this browser, else null.
 */
export async function loadOptionalUserPreferences(): Promise<UserPreferences | null> {
  const cached = readCachedPreferences()
  try {
    const token = await getOptionalAccessToken()
    if (!token) return cached
    const remote = await getPreferences(token)
    cachePreferences(remote)
    return remote
  } catch {
    return cached
  }
}
