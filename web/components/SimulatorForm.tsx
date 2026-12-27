'use client'

import { useState, useEffect, useRef } from 'react'
import { useRouter } from 'next/navigation'
import { simulate, getProfile, refreshRate, SimulateRequest, ApiError, type CountryProfile } from '@/lib/api'
import {
  COUNTRIES,
  OPTIMIZATION_PREFERENCES,
  DEFAULT_OPTIMIZATION_PREFERENCE,
  SESSION_CLONE_KEY,
  type ProfileQuality,
} from '@/lib/constants'
import { storeResultSession } from '@/lib/resultSession'
import { loadOptionalUserPreferences } from '@/lib/userPreferences'
import { useI18n, type TranslationKey } from '@/lib/i18n'
import { useTour } from '@/hooks/useTour'
import TourTooltip from '@/components/TourTooltip'

const PREFERENCE_LABEL_KEY: Record<(typeof OPTIMIZATION_PREFERENCES)[number], TranslationKey> = {
  balanced: 'pref.balanced',
  minimize_total_cost: 'pref.minimize_total_cost',
  minimize_monthly_payment: 'pref.minimize_monthly_payment',
  minimize_duration: 'pref.minimize_duration',
  minimize_down_payment: 'pref.minimize_down_payment',
}

const inputClass = 'border dark:border-gray-600 rounded px-3 py-2 bg-white dark:bg-gray-800 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-black dark:focus:ring-gray-400'
const selectClass = 'border dark:border-gray-600 rounded px-3 py-2 bg-white dark:bg-gray-800 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-black dark:focus:ring-gray-400'

interface ProfileOverrides {
  annual_interest_rate_pct: string
  insurance_rate_pct: string
  min_down_pct: string
  max_debt_pct: string
  max_duration_months: string
}

const EMPTY_OVERRIDES: ProfileOverrides = {
  annual_interest_rate_pct: '',
  insurance_rate_pct: '',
  min_down_pct: '',
  max_debt_pct: '',
  max_duration_months: '',
}

function pctToFraction(pct: string): string | undefined {
  if (!pct.trim()) return undefined
  const n = parseFloat(pct)
  if (isNaN(n)) return undefined
  return String(n / 100)
}

function overridesKey(country: string, profileQuality: string) {
  return `profile_overrides_${country}_${profileQuality || 'average'}`
}

function buildProfileOverrides(p: CountryProfile, profileQuality: string): ProfileOverrides {
  const isBest = profileQuality === 'best'
  const annualRate = isBest ? p.annual_rate_best : p.annual_rate_average
  const insuranceRate = isBest ? p.insurance_rate_best : p.insurance_rate_average
  return {
    annual_interest_rate_pct: (parseFloat(annualRate) * 100).toFixed(4),
    insurance_rate_pct: (parseFloat(insuranceRate) * 100).toFixed(4),
    min_down_pct: (parseFloat(p.min_down_payment_ratio) * 100).toFixed(2),
    max_debt_pct: (parseFloat(p.max_debt_ratio) * 100).toFixed(2),
    max_duration_months: String(p.max_loan_duration_months),
  }
}

export default function SimulatorForm() {
  const router = useRouter()
  const { t } = useI18n()
  const { step, totalSteps, next, skip, restart, done } = useTour()
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [form, setForm] = useState({
    property_price: '',
    monthly_net_income: '',
    available_savings: '',
    country: '',
    profile_quality: '',
    optimization_preference: DEFAULT_OPTIMIZATION_PREFERENCE as string,
    include_schedule: false,
    purchase_taxes: '',
    fixed_loan_duration_months: '',
    max_monthly_payment: '',
    preferred_down_payment: '',
    opportunity_cost_rate_pct: '',
  })
  const [showAdvanced, setShowAdvanced] = useState(false)
  // Fields the user changed: saved preferences that load later must not undo them.
  const touched = useRef(new Set<string>())

  // C4 — custom profile overrides
  const [overrides, setOverrides] = useState<ProfileOverrides>(EMPTY_OVERRIDES)
  const [showCustomProfile, setShowCustomProfile] = useState(false)
  const [loadingProfile, setLoadingProfile] = useState(false)

  // C3 — live rate
  const [liveRatePct, setLiveRatePct] = useState<string | null>(null)
  // Which country and quality the overrides belong to: a response that arrives after
  // the user switched must not be applied to the new selection.
  const activeKey = useRef<string | null>(null)
  const [refreshingRate, setRefreshingRate] = useState(false)
  const [refreshRateError, setRefreshRateError] = useState(false)

  // Restore clone data, or hydrate saved user preferences when not cloning
  useEffect(() => {
    const raw = sessionStorage.getItem(SESSION_CLONE_KEY)
    if (raw) {
      sessionStorage.removeItem(SESSION_CLONE_KEY)
      try {
        const inputs = JSON.parse(raw)
        const hasAdvanced = Boolean(
          inputs.purchase_taxes ||
          inputs.fixed_loan_duration_months ||
          inputs.max_monthly_payment ||
          inputs.preferred_down_payment ||
          inputs.opportunity_cost_rate
        )
        if (hasAdvanced) setShowAdvanced(true)
        setForm(f => ({
          ...f,
          property_price: inputs.property_price ?? f.property_price,
          monthly_net_income: inputs.monthly_net_income ?? f.monthly_net_income,
          available_savings: inputs.available_savings ?? f.available_savings,
          country: inputs.country ?? f.country,
          profile_quality: inputs.profile_quality ?? f.profile_quality,
          optimization_preference: inputs.optimization_preference ?? f.optimization_preference,
          include_schedule: inputs.include_schedule ?? f.include_schedule,
          purchase_taxes: inputs.purchase_taxes ?? f.purchase_taxes,
          fixed_loan_duration_months: inputs.fixed_loan_duration_months ? String(inputs.fixed_loan_duration_months) : f.fixed_loan_duration_months,
          max_monthly_payment: inputs.max_monthly_payment ?? f.max_monthly_payment,
          preferred_down_payment: inputs.preferred_down_payment ?? f.preferred_down_payment,
          opportunity_cost_rate_pct: inputs.opportunity_cost_rate
            ? (parseFloat(inputs.opportunity_cost_rate) * 100).toFixed(2)
            : f.opportunity_cost_rate_pct,
        }))
      } catch {
        // ignore malformed clone data
      }
      return
    }

    let cancelled = false
    loadOptionalUserPreferences().then(prefs => {
      if (cancelled || !prefs) return
      setForm(f => ({
        ...f,
        country: touched.current.has('country') ? f.country : prefs.default_country || f.country,
        optimization_preference: touched.current.has('optimization_preference')
          ? f.optimization_preference
          : prefs.default_optimization_preference || f.optimization_preference,
      }))
    })
    return () => { cancelled = true }
  }, [])

  // C4 — load profile when country or profile quality changes
  useEffect(() => {
    setLiveRatePct(null)
    setRefreshRateError(false)
    if (!form.country) {
      activeKey.current = null
      setOverrides(EMPTY_OVERRIDES)
      return
    }
    const key = overridesKey(form.country, form.profile_quality)
    activeKey.current = key
    // Try sessionStorage first
    const stored = sessionStorage.getItem(key)
    if (stored) {
      try { setOverrides(JSON.parse(stored)); setLoadingProfile(false); return } catch { /* ignore malformed */ }
    }
    // Fetch profile defaults
    setLoadingProfile(true)
    getProfile(form.country)
      .then(p => {
        if (activeKey.current !== key) return
        const next = buildProfileOverrides(p, form.profile_quality)
        setOverrides(next)
        sessionStorage.setItem(key, JSON.stringify(next))
      })
      .catch(() => { /* ignore fetch errors */ })
      .finally(() => { if (activeKey.current === key) setLoadingProfile(false) })
  }, [form.country, form.profile_quality])

  function set(field: string, value: string | boolean) {
    touched.current.add(field)
    setForm(f => ({ ...f, [field]: value }))
  }

  function setOverride(field: keyof ProfileOverrides, value: string) {
    setOverrides(prev => {
      const next = { ...prev, [field]: value }
      if (form.country) {
        sessionStorage.setItem(overridesKey(form.country, form.profile_quality), JSON.stringify(next))
      }
      return next
    })
  }

  function resetOverrides() {
    if (!form.country) return
    const key = overridesKey(form.country, form.profile_quality)
    sessionStorage.removeItem(key)
    setOverrides(EMPTY_OVERRIDES)
    // Re-trigger profile load
    setLoadingProfile(true)
    getProfile(form.country)
      .then(p => {
        if (activeKey.current !== key) return
        const next = buildProfileOverrides(p, form.profile_quality)
        setOverrides(next)
        sessionStorage.setItem(key, JSON.stringify(next))
      })
      .catch(() => { /* ignore fetch errors */ })
      .finally(() => { if (activeKey.current === key) setLoadingProfile(false) })
  }

  // C3 — refresh live rate
  async function handleRefreshRate() {
    if (!form.country) return
    const key = overridesKey(form.country, form.profile_quality)
    setRefreshingRate(true)
    setRefreshRateError(false)
    setLiveRatePct(null)
    try {
      const res = await refreshRate(form.country)
      if (activeKey.current !== key) return
      const pct = (parseFloat(res.annual_rate_average) * 100).toFixed(4)
      setLiveRatePct(pct)
      setOverride('annual_interest_rate_pct', pct)
    } catch {
      if (activeKey.current === key) setRefreshRateError(true)
    } finally {
      setRefreshingRate(false)
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      const req: SimulateRequest = {
        property_price: form.property_price,
        monthly_net_income: form.monthly_net_income,
        available_savings: form.available_savings,
        optimization_preference: form.optimization_preference,
        include_sweet_spot: true,
        include_schedule: form.include_schedule,
        ...(form.country && { country: form.country }),
        ...(form.profile_quality && { profile_quality: form.profile_quality as ProfileQuality }),
      }
      // C4 — apply overrides when custom profile is expanded; always honor a refreshed live rate
      if (form.country && showCustomProfile) {
        const frac = pctToFraction(overrides.annual_interest_rate_pct)
        if (frac) req.annual_interest_rate = frac
        const ins = pctToFraction(overrides.insurance_rate_pct)
        if (ins) req.insurance_rate = ins
        const minDown = pctToFraction(overrides.min_down_pct)
        if (minDown) req.min_down_payment_ratio = minDown
        const maxDebt = pctToFraction(overrides.max_debt_pct)
        if (maxDebt) req.max_debt_ratio = maxDebt
        const dur = parseInt(overrides.max_duration_months)
        if (!isNaN(dur) && dur > 0) req.max_loan_duration_months = dur
      } else if (form.country && liveRatePct) {
        const frac = pctToFraction(liveRatePct)
        if (frac) req.annual_interest_rate = frac
      }
      // Advanced optional constraints
      if (form.purchase_taxes.trim()) req.purchase_taxes = form.purchase_taxes.trim()
      if (form.fixed_loan_duration_months.trim()) {
        const fixedDur = parseInt(form.fixed_loan_duration_months, 10)
        if (!isNaN(fixedDur) && fixedDur > 0) req.fixed_loan_duration_months = fixedDur
      }
      if (form.max_monthly_payment.trim()) req.max_monthly_payment = form.max_monthly_payment.trim()
      if (form.preferred_down_payment.trim()) req.preferred_down_payment = form.preferred_down_payment.trim()
      const oppRate = pctToFraction(form.opportunity_cost_rate_pct)
      if (oppRate) req.opportunity_cost_rate = oppRate
      // The API saves the simulation to the user's history when it gets a token.
      // Loaded on submit to keep the Supabase client out of this public page's bundle.
      const { getOptionalAccessToken } = await import('@/lib/supabase')
      const result = await simulate(req, await getOptionalAccessToken())
      storeResultSession(result, req)
      router.push('/results')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t('form.error_generic'))
    } finally {
      setLoading(false)
    }
  }

  const tourProps = (tourStep: number) => ({
    active: step === tourStep,
    step: tourStep,
    total: totalSteps,
    nextLabel: tourStep === totalSteps - 1 ? t('tour.done') : t('tour.next'),
    skipLabel: t('tour.skip'),
    onNext: next,
    onSkip: skip,
  })

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-5 w-full max-w-lg">
      <TourTooltip title={t('tour.step1_title')} description={t('tour.step1_desc')} {...tourProps(0)}>
        <div className="flex flex-col gap-1">
          <label htmlFor="property_price" className="text-sm font-medium">{t('form.property_price')}</label>
          <input
            id="property_price"
            type="number" min="0" step="any" required
            placeholder="300000"
            value={form.property_price}
            onChange={e => set('property_price', e.target.value)}
            className={inputClass}
          />
        </div>
      </TourTooltip>

      <TourTooltip title={t('tour.step2_title')} description={t('tour.step2_desc')} {...tourProps(1)}>
        <div className="flex flex-col gap-1">
          <label htmlFor="monthly_net_income" className="text-sm font-medium">{t('form.monthly_net_income')}</label>
          <input
            id="monthly_net_income"
            type="number" min="0" step="any" required
            placeholder="3500"
            value={form.monthly_net_income}
            onChange={e => set('monthly_net_income', e.target.value)}
            className={inputClass}
          />
        </div>
      </TourTooltip>

      <TourTooltip title={t('tour.step3_title')} description={t('tour.step3_desc')} {...tourProps(2)}>
        <div className="flex flex-col gap-1">
          <label htmlFor="available_savings" className="text-sm font-medium">{t('form.available_savings')}</label>
          <input
            id="available_savings"
            type="number" min="0" step="any" required
            placeholder="60000"
            value={form.available_savings}
            onChange={e => set('available_savings', e.target.value)}
            className={inputClass}
          />
        </div>
      </TourTooltip>

      <TourTooltip title={t('tour.step4_title')} description={t('tour.step4_desc')} {...tourProps(3)}>
        <div className="flex flex-col gap-3">
          <div className="grid grid-cols-2 gap-4">
            <div className="flex flex-col gap-1">
              <label htmlFor="country" className="text-sm font-medium">{t('form.country')}</label>
              <select
                id="country"
                value={form.country}
                onChange={e => set('country', e.target.value)}
                className={selectClass}
              >
                <option value="">{t('form.country_auto')}</option>
                {COUNTRIES.map(c => <option key={c} value={c}>{c}</option>)}
              </select>
            </div>

            <div className="flex flex-col gap-1">
              <label htmlFor="profile_quality" className="text-sm font-medium">{t('form.profile_quality')}</label>
              <select
                id="profile_quality"
                value={form.profile_quality}
                onChange={e => set('profile_quality', e.target.value)}
                className={selectClass}
              >
                <option value="">{t('form.profile_default')}</option>
                <option value="average">{t('form.profile_average')}</option>
                <option value="best">{t('form.profile_best')}</option>
              </select>
            </div>
          </div>

          {/* C3 — Live rate refresh. The sources only publish a market average, which would
              replace the lower rate of the 'best' profile. */}
          {form.country && form.profile_quality !== 'best' && (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleRefreshRate}
                disabled={refreshingRate}
                aria-label={refreshingRate ? t('aria.loading') : t('profile.refresh_rate')}
                className="flex items-center justify-center min-w-[150px] min-h-[26px] text-xs text-gray-500 dark:text-gray-400 hover:text-black dark:hover:text-white disabled:opacity-40 transition-colors border dark:border-gray-600 rounded px-2 py-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gray-400"
              >
                {refreshingRate ? (
                  <svg aria-hidden="true" className="animate-spin h-3.5 w-3.5" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                    <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                  </svg>
                ) : (
                  t('profile.refresh_rate')
                )}
              </button>
              {liveRatePct && (
                <span className="text-xs bg-green-100 dark:bg-green-900 text-green-800 dark:text-green-200 rounded px-2 py-0.5">
                  {t('profile.live_badge')}: {liveRatePct}%
                </span>
              )}
              {refreshRateError && (
                <span className="text-xs text-red-500">{t('profile.refresh_error')}</span>
              )}
            </div>
          )}

          {/* C4 — Custom profile overrides */}
          {form.country && (
            <details
              open={showCustomProfile}
              onToggle={e => setShowCustomProfile((e.currentTarget as HTMLDetailsElement).open)}
            >
              <summary
                className="text-sm font-medium cursor-pointer text-gray-600 dark:text-gray-400 hover:text-gray-900 dark:hover:text-gray-100 select-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gray-400 rounded"
              >
                {t('profile.customize')}
                {showCustomProfile ? ' ▲' : ' ▼'}
              </summary>
              <div id="custom-profile-overrides" className="mt-3 flex flex-col gap-3">
                {loadingProfile ? (
                  <div role="status" className="flex justify-center py-2" aria-live="polite" aria-busy="true" aria-label={t('profile.loading')}>
                    <svg aria-hidden="true" className="animate-spin h-5 w-5 text-gray-500 dark:text-gray-400" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                    </svg>
                  </div>
                ) : (
                  <>
                    <div className="grid grid-cols-2 gap-3">
                      <div className="flex flex-col gap-1">
                        <label htmlFor="override_annual_interest_rate_pct" className="text-xs font-medium text-gray-600 dark:text-gray-400">{t('profile.annual_rate')}</label>
                        <input
                          id="override_annual_interest_rate_pct"
                          type="number" min="0" max="99" step="0.0001"
                          value={overrides.annual_interest_rate_pct}
                          onChange={e => setOverride('annual_interest_rate_pct', e.target.value)}
                          className={`${inputClass} text-sm`}
                        />
                      </div>
                      <div className="flex flex-col gap-1">
                        <label htmlFor="override_insurance_rate_pct" className="text-xs font-medium text-gray-600 dark:text-gray-400">{t('profile.insurance_rate')}</label>
                        <input
                          id="override_insurance_rate_pct"
                          type="number" min="0" max="99" step="0.0001"
                          value={overrides.insurance_rate_pct}
                          onChange={e => setOverride('insurance_rate_pct', e.target.value)}
                          className={`${inputClass} text-sm`}
                        />
                      </div>
                      <div className="flex flex-col gap-1">
                        <label htmlFor="override_min_down_pct" className="text-xs font-medium text-gray-600 dark:text-gray-400">{t('profile.min_down')}</label>
                        <input
                          id="override_min_down_pct"
                          type="number" min="0" max="100" step="0.01"
                          value={overrides.min_down_pct}
                          onChange={e => setOverride('min_down_pct', e.target.value)}
                          className={`${inputClass} text-sm`}
                        />
                      </div>
                      <div className="flex flex-col gap-1">
                        <label htmlFor="override_max_debt_pct" className="text-xs font-medium text-gray-600 dark:text-gray-400">{t('profile.max_debt')}</label>
                        <input
                          id="override_max_debt_pct"
                          type="number" min="0" max="100" step="0.01"
                          value={overrides.max_debt_pct}
                          onChange={e => setOverride('max_debt_pct', e.target.value)}
                          className={`${inputClass} text-sm`}
                        />
                      </div>
                      <div className="flex flex-col gap-1">
                        <label htmlFor="override_max_duration_months" className="text-xs font-medium text-gray-600 dark:text-gray-400">{t('profile.max_duration')}</label>
                        <input
                          id="override_max_duration_months"
                          type="number" min="1" max="600" step="1"
                          value={overrides.max_duration_months}
                          onChange={e => setOverride('max_duration_months', e.target.value)}
                          className={`${inputClass} text-sm`}
                        />
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={resetOverrides}
                      className="text-xs text-gray-400 hover:text-gray-600 dark:hover:text-gray-300 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gray-400 rounded"
                    >
                      {t('profile.reset')}
                    </button>
                  </>
                )}
              </div>
            </details>
          )}
        </div>
      </TourTooltip>

      <TourTooltip title={t('tour.step5_title')} description={t('tour.step5_desc')} {...tourProps(4)}>
        <div className="flex flex-col gap-1">
          <label htmlFor="optimization_preference" className="text-sm font-medium">{t('form.optimization_preference')}</label>
          <select
            id="optimization_preference"
            value={form.optimization_preference}
            onChange={e => set('optimization_preference', e.target.value)}
            className={selectClass}
          >
            {OPTIMIZATION_PREFERENCES.map(p => (
              <option key={p} value={p}>{t(PREFERENCE_LABEL_KEY[p])}</option>
            ))}
          </select>
        </div>
      </TourTooltip>

      <details
        open={showAdvanced}
        onToggle={e => setShowAdvanced((e.currentTarget as HTMLDetailsElement).open)}
        // An invalid field in a closed section blocks the submit with no visible reason.
        onInvalidCapture={() => setShowAdvanced(true)}
        className="border dark:border-gray-700 rounded-lg px-4 py-3"
      >
        <summary className="text-sm font-medium cursor-pointer text-gray-600 dark:text-gray-400 hover:text-gray-900 dark:hover:text-gray-100 select-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gray-400 rounded">
          {t('form.advanced_options')}
          {showAdvanced ? ' ▲' : ' ▼'}
        </summary>
        <div className="mt-3 grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div className="flex flex-col gap-1">
            <label htmlFor="purchase_taxes" className="text-xs font-medium text-gray-600 dark:text-gray-400">{t('form.purchase_taxes')}</label>
            <input
              id="purchase_taxes"
              type="number" min="0" step="any"
              value={form.purchase_taxes}
              onChange={e => set('purchase_taxes', e.target.value)}
              className={`${inputClass} text-sm`}
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="fixed_loan_duration_months" className="text-xs font-medium text-gray-600 dark:text-gray-400">{t('form.fixed_duration')}</label>
            <input
              id="fixed_loan_duration_months"
              type="number" min="12" max="600" step="1"
              value={form.fixed_loan_duration_months}
              onChange={e => set('fixed_loan_duration_months', e.target.value)}
              className={`${inputClass} text-sm`}
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="max_monthly_payment" className="text-xs font-medium text-gray-600 dark:text-gray-400">{t('form.max_monthly_payment')}</label>
            <input
              id="max_monthly_payment"
              type="number" min="0" step="any"
              value={form.max_monthly_payment}
              onChange={e => set('max_monthly_payment', e.target.value)}
              className={`${inputClass} text-sm`}
            />
          </div>
          <div className="flex flex-col gap-1">
            <label htmlFor="preferred_down_payment" className="text-xs font-medium text-gray-600 dark:text-gray-400">{t('form.preferred_down_payment')}</label>
            <input
              id="preferred_down_payment"
              type="number" min="0" step="any"
              value={form.preferred_down_payment}
              onChange={e => set('preferred_down_payment', e.target.value)}
              className={`${inputClass} text-sm`}
            />
          </div>
          <div className="flex flex-col gap-1 sm:col-span-2">
            <label htmlFor="opportunity_cost_rate_pct" className="text-xs font-medium text-gray-600 dark:text-gray-400">{t('form.opportunity_cost_rate')}</label>
            <input
              id="opportunity_cost_rate_pct"
              type="number" min="0" max="50" step="0.1"
              value={form.opportunity_cost_rate_pct}
              onChange={e => set('opportunity_cost_rate_pct', e.target.value)}
              className={`${inputClass} text-sm`}
            />
          </div>
        </div>
      </details>

      <label htmlFor="include_schedule" className="flex items-center gap-2 text-sm">
        <input
          id="include_schedule"
          type="checkbox"
          checked={form.include_schedule}
          onChange={e => set('include_schedule', e.target.checked)}
        />
        {t('form.include_schedule')}
      </label>

      {error && <p className="text-red-500 text-sm">{error}</p>}

      <button
        type="submit"
        disabled={loading}
        aria-label={loading ? t('aria.loading') : t('form.submit')}
        className="flex items-center justify-center min-h-[48px] rounded-lg bg-black text-white dark:bg-white dark:text-black px-6 py-3 font-medium hover:bg-gray-800 dark:hover:bg-gray-200 transition-colors disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-black dark:focus-visible:ring-white dark:focus-visible:ring-offset-gray-900"
      >
        {loading ? (
          <svg aria-hidden="true" className="animate-spin h-5 w-5 text-white dark:text-black" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
            <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
          </svg>
        ) : (
          t('form.submit')
        )}
      </button>

      {done && (
        <button
          type="button"
          onClick={restart}
          className="text-xs text-gray-400 hover:text-gray-600 dark:hover:text-gray-300 text-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gray-400 rounded px-1 py-0.5"
        >
          {t('tour.restart')}
        </button>
      )}
    </form>
  )
}
