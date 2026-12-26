'use client'

import { Suspense, useEffect, useState } from 'react'
import { useSearchParams } from 'next/navigation'
import Link from 'next/link'
import { signInWithMagicLink } from '@/lib/supabase'
import { useI18n } from '@/lib/i18n'
import { DarkModeToggle } from '@/components/DarkModeToggle'
import { LocaleToggle } from '@/components/LocaleToggle'

const RESEND_COOLDOWN_SECONDS = 30

function safeNextParam(raw: string | null): string | null {
  if (!raw || !raw.startsWith('/') || raw.startsWith('//') || raw.startsWith('/\\')) {
    return null
  }
  return raw
}

function AuthPageInner() {
  const { t } = useI18n()
  const searchParams = useSearchParams()
  const [email, setEmail] = useState('')
  const [submitted, setSubmitted] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [cooldown, setCooldown] = useState(0)

  useEffect(() => {
    if (searchParams.get('error') === 'callback_failed') {
      setError(t('auth.callback_failed'))
    }
  }, [searchParams, t])

  useEffect(() => {
    if (cooldown <= 0) return
    const timer = setTimeout(() => setCooldown(c => Math.max(0, c - 1)), 1000)
    return () => clearTimeout(timer)
  }, [cooldown])

  function buildRedirectUrl(): string {
    const nextPath = safeNextParam(searchParams.get('next'))
    const base = `${location.origin}/auth/callback`
    return nextPath ? `${base}?next=${encodeURIComponent(nextPath)}` : base
  }

  async function sendLink() {
    setError(null)
    setLoading(true)
    try {
      const { error } = await signInWithMagicLink(email, buildRedirectUrl())
      if (error) {
        const isRateLimit =
          error.status === 429 || /rate limit|too many/i.test(error.message ?? '')
        setError(isRateLimit ? t('auth.rate_limited') : t('auth.send_error'))
      } else {
        setSubmitted(true)
        setCooldown(RESEND_COOLDOWN_SECONDS)
      }
    } catch {
      setError(t('auth.timeout_error'))
    } finally {
      setLoading(false)
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    await sendLink()
  }

  if (submitted) {
    return (
      <main className="flex min-h-screen flex-col items-center justify-center gap-6 p-8 text-center">
        <div className="absolute top-4 right-4 flex items-center gap-3">
          <DarkModeToggle />
          <LocaleToggle />
        </div>
        <p className="text-lg">{t('auth.check_inbox')}</p>
        {error && <p className="text-red-500 text-sm">{error}</p>}
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={sendLink}
            disabled={loading || cooldown > 0}
            className="rounded-lg border dark:border-gray-700 px-5 py-3 text-sm font-medium hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-gray-400 dark:focus-visible:ring-offset-gray-900"
          >
            {cooldown > 0 ? `${t('auth.resend_wait')} (${cooldown}s)` : t('auth.resend')}
          </button>
          <Link
            href="/"
            className="rounded-lg bg-black text-white dark:bg-white dark:text-black px-6 py-3 text-sm font-medium hover:bg-gray-800 dark:hover:bg-gray-200 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-black dark:focus-visible:ring-white dark:focus-visible:ring-offset-gray-900"
          >
            {t('nav.home')}
          </Link>
        </div>
      </main>
    )
  }

  return (
    <main className="flex min-h-screen items-center justify-center">
      <div className="absolute top-4 right-4 flex items-center gap-3">
        <DarkModeToggle />
        <LocaleToggle />
      </div>
      <form onSubmit={handleSubmit} className="flex flex-col gap-4 w-80">
        <h1 className="text-2xl font-semibold">{t('auth.title')}</h1>
        <div className="flex flex-col gap-1">
          <label htmlFor="email" className="sr-only">{t('auth.email_label')}</label>
          <input
            id="email"
            type="email"
            placeholder={t('auth.email_placeholder')}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
            className="border dark:border-gray-600 rounded px-3 py-2 bg-white dark:bg-gray-800 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-black dark:focus:ring-gray-400"
          />
        </div>
        {error && <p className="text-red-500 text-sm">{error}</p>}
        <button
          type="submit"
          disabled={loading}
          aria-label={loading ? t('aria.loading') : t('auth.send')}
          className="flex items-center justify-center min-h-[40px] bg-black text-white dark:bg-white dark:text-black rounded px-4 py-2 hover:bg-gray-800 dark:hover:bg-gray-200 transition-colors disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-black dark:focus-visible:ring-white dark:focus-visible:ring-offset-gray-900"
        >
          {loading ? (
            <svg aria-hidden="true" className="animate-spin h-5 w-5 text-white dark:text-black" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
              <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
              <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
            </svg>
          ) : (
            t('auth.send')
          )}
        </button>
      </form>
    </main>
  )
}

export default function AuthPage() {
  return (
    <Suspense fallback={null}>
      <AuthPageInner />
    </Suspense>
  )
}
