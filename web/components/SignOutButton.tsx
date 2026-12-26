'use client'

import { useState } from 'react'
import { useRouter } from 'next/navigation'
import { createClient } from '@/lib/supabase'
import { clearCachedPreferences } from '@/lib/userPreferences'
import { useI18n } from '@/lib/i18n'

interface Props {
  onSignedOut?: () => void
  className?: string
}

export function SignOutButton({ onSignedOut, className }: Props) {
  const router = useRouter()
  const { t } = useI18n()
  const [signingOut, setSigningOut] = useState(false)
  const [failed, setFailed] = useState(false)

  async function handleSignOut() {
    setSigningOut(true)
    setFailed(false)
    try {
      if (process.env.NEXT_PUBLIC_SUPABASE_URL && process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY) {
        const supabase = createClient()
        // 'local' removes the session from this device before calling the server, so it
        // works offline. The default scope can fail and leave the user signed in.
        await supabase.auth.signOut({ scope: 'local' })
      }
      clearCachedPreferences()
      // Simulations kept for /results and /simulate include the user's income and savings.
      sessionStorage.clear()
      if (onSignedOut) {
        onSignedOut()
      } else {
        router.push('/')
        router.refresh()
      }
    } catch {
      setFailed(true)
    } finally {
      setSigningOut(false)
    }
  }

  return (
    <>
    <button
      type="button"
      onClick={handleSignOut}
      disabled={signingOut}
      className={
        className ??
        'text-sm text-gray-500 dark:text-gray-400 hover:text-gray-800 dark:hover:text-gray-200 disabled:opacity-50 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gray-400 rounded'
      }
    >
      {t('nav.signout')}
    </button>
    {failed && <span role="alert" className="text-sm text-red-500">{t('error.generic')}</span>}
    </>
  )
}
