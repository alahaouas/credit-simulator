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

  async function handleSignOut() {
    setSigningOut(true)
    try {
      if (process.env.NEXT_PUBLIC_SUPABASE_URL && process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY) {
        const supabase = createClient()
        await supabase.auth.signOut()
      }
      clearCachedPreferences()
      if (onSignedOut) {
        onSignedOut()
      } else {
        router.push('/')
        router.refresh()
      }
    } finally {
      setSigningOut(false)
    }
  }

  return (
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
  )
}
