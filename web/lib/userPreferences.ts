import { getPreferences, type UserPreferences } from '@/lib/api'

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
 * Load user preferences for signed-in users without pulling Supabase into the
 * initial bundle of public pages. Returns null when signed out and no cached
 * preferences exist.
 */
export async function loadOptionalUserPreferences(): Promise<UserPreferences | null> {
  const cached = readCachedPreferences()
  if (!process.env.NEXT_PUBLIC_SUPABASE_URL || !process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY) {
    return cached
  }
  try {
    const { getOptionalAccessToken } = await import('@/lib/supabase')
    const token = await getOptionalAccessToken()
    if (!token) return cached
    const remote = await getPreferences(token)
    cachePreferences(remote)
    return remote
  } catch {
    return cached
  }
}
