'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { SimulateRequest, SimulateResponse, SimulateAllResponse, simulateAll, ApiError, OptimizedResult } from '@/lib/api'
import { fmtCurrency } from '@/lib/calculators'
import { DEFAULT_CURRENCY_DISPLAY, DEFAULT_CURRENCY_SYMBOL, SESSION_INPUTS_KEY, SESSION_RESULT_KEY, SESSION_ALL_PREFS_KEY, type CurrencyDisplay } from '@/lib/constants'
import { OPTIMIZATION_PREFERENCES } from '@/lib/constants'
import { CurrencyDisplayProvider } from '@/lib/currencyDisplay'
import { loadOptionalUserPreferences } from '@/lib/userPreferences'
import { useI18n, type TranslationKey } from '@/lib/i18n'
import dynamic from 'next/dynamic'
import AmortizationTable from '@/components/AmortizationTable'
import { DarkModeToggle } from '@/components/DarkModeToggle'
import { LocaleToggle } from '@/components/LocaleToggle'
import WhatIfPanel from '@/components/WhatIfPanel'
import EarlyRepaymentPanel from '@/components/EarlyRepaymentPanel'
import RefinancingBreakEvenPanel from '@/components/RefinancingBreakEvenPanel'
import OpportunityCostPanel from '@/components/OpportunityCostPanel'
import SweetSpotHeatmap from '@/components/SweetSpotHeatmap'
import PurchaseTaxPanel from '@/components/PurchaseTaxPanel'

const LoanChart = dynamic(() => import('@/components/LoanChart'), {
  ssr: false,
  // Reserve the chart's height (heading + 260px plot) while the recharts chunk
  // loads so AmortizationTable below does not jump out of the viewport on mobile.
  loading: () => <div className="mt-6 h-[292px]" aria-hidden="true" />,
})

const PREFERENCE_LABEL_KEY: Record<string, TranslationKey> = {
  balanced: 'pref.balanced',
  minimize_total_cost: 'pref.minimize_total_cost',
  minimize_monthly_payment: 'pref.minimize_monthly_payment',
  minimize_duration: 'pref.minimize_duration',
  minimize_down_payment: 'pref.minimize_down_payment',
}

function fmt(val: string | number, currency = '', display: CurrencyDisplay = DEFAULT_CURRENCY_DISPLAY) {
  return fmtCurrency(val, currency, { display })
}

function csvField(value: string | number): string {
  let s = String(value)
  // Plain negative numbers are data, not formulas: quoting would turn them into text.
  if (/^[=+\-@\t\r]/.test(s) && !/^-\d+(\.\d+)?$/.test(s)) {
    s = `'${s}`
  }
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}

function sanitizeFilenameToken(raw: string): string {
  return raw.replace(/[^A-Za-z0-9_-]/g, '') || 'schedule'
}

function exportScheduleToCsv(rows: SimulateResponse['schedule'], currency: string) {
  if (!rows) return
  const headers = ['Period', 'Opening Balance', 'Monthly Installment', 'Principal', 'Interest', 'Insurance', 'Closing Balance']
  const lines = [
    headers.join(','),
    ...rows.map(r =>
      [r.period, r.opening_balance, r.monthly_installment, r.principal_component, r.interest_component, r.insurance_component, r.closing_balance]
        .map(csvField)
        .join(',')
    ),
  ]
  const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `amortization_${sanitizeFilenameToken(currency)}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

function StatCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border dark:border-gray-700 p-4 flex flex-col gap-1">
      <span className="text-xs text-gray-500 dark:text-gray-400 uppercase tracking-wide">{label}</span>
      <span className="text-lg font-semibold">{value}</span>
    </div>
  )
}

export default function ResultsPage() {
  const { t } = useI18n()
  const [data, setData] = useState<SimulateResponse | null>(null)
  const [inputs, setInputs] = useState<SimulateRequest | null>(null)
  const [allPrefs, setAllPrefs] = useState<SimulateAllResponse | null>(null)
  const [allPrefsLoading, setAllPrefsLoading] = useState(false)
  const [allPrefsError, setAllPrefsError] = useState<string | null>(null)
  const [activeTab, setActiveTab] = useState<string>('balanced')
  const [currencyDisplay, setCurrencyDisplay] = useState<CurrencyDisplay>(DEFAULT_CURRENCY_DISPLAY)

  useEffect(() => {
    const raw = sessionStorage.getItem(SESSION_RESULT_KEY)
    if (raw) {
      try { setData(JSON.parse(raw)) } catch { /* ignore malformed */ }
    }
    const rawInputs = sessionStorage.getItem(SESSION_INPUTS_KEY)
    if (rawInputs) {
      try { setInputs(JSON.parse(rawInputs)) } catch { /* ignore malformed */ }
    }
    const rawAll = sessionStorage.getItem(SESSION_ALL_PREFS_KEY)
    if (rawAll) {
      try { setAllPrefs(JSON.parse(rawAll)) } catch { /* ignore malformed */ }
    }
    let cancelled = false
    loadOptionalUserPreferences().then(prefs => {
      if (!cancelled && prefs?.currency_display) {
        setCurrencyDisplay(prefs.currency_display)
      }
    })
    return () => { cancelled = true }
  }, [])

  // Browsers print without backgrounds, so dark mode would put light text on white paper.
  useEffect(() => {
    const root = document.documentElement
    let wasDark = false
    const toLight = () => { wasDark = root.classList.contains('dark'); root.classList.remove('dark') }
    const restore = () => { if (wasDark) root.classList.add('dark') }
    window.addEventListener('beforeprint', toLight)
    window.addEventListener('afterprint', restore)
    return () => {
      window.removeEventListener('beforeprint', toLight)
      window.removeEventListener('afterprint', restore)
    }
  }, [])

  async function handleCompareAll() {
    if (!inputs) return
    setAllPrefsLoading(true)
    setAllPrefsError(null)
    try {
      const resp = await simulateAll(inputs)
      setAllPrefs(resp)
      sessionStorage.setItem(SESSION_ALL_PREFS_KEY, JSON.stringify(resp))
    } catch (err) {
      setAllPrefsError(err instanceof ApiError ? err.message : t('error.generic'))
    } finally {
      setAllPrefsLoading(false)
    }
  }

  if (!data) {
    return (
      <main className="flex min-h-screen items-center justify-center">
        <div className="text-center">
          <p className="text-gray-500 dark:text-gray-400 mb-4">{t('results.no_results')}</p>
          <Link href="/simulate" className="rounded-lg bg-black text-white dark:bg-white dark:text-black px-6 py-3 font-medium hover:bg-gray-800 dark:hover:bg-gray-200 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-black dark:focus-visible:ring-white dark:focus-visible:ring-offset-gray-900">
            {t('nav.run')}
          </Link>
        </div>
      </main>
    )
  }

  const { result, sweet_spot, schedule } = data
  const { plan, currency } = result
  const c = currency || DEFAULT_CURRENCY_SYMBOL
  const fmtMoney = (val: string | number, cur = c) => fmt(val, cur, currencyDisplay)
  const monthlyIncome = parseFloat(result.monthly_net_income)
  const dtiPct = monthlyIncome > 0 ? (parseFloat(plan.monthly_installment) / monthlyIncome) * 100 : null
  const prefKey = PREFERENCE_LABEL_KEY[result.optimization_preference]
  const prefLabel = prefKey ? t(prefKey) : result.optimization_preference.replace(/_/g, ' ')

  return (
    <CurrencyDisplayProvider value={currencyDisplay}>
    <main className="min-h-screen p-8 max-w-4xl mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-4 mb-8">
        <h1 className="text-3xl font-bold tracking-tight">{t('results.title')}</h1>
        <div className="flex flex-wrap items-center gap-3 print:hidden">
          <DarkModeToggle />
          <LocaleToggle />
          <button
            type="button"
            onClick={() => window.print()}
            className="inline-flex items-center justify-center min-h-[38px] text-sm border dark:border-gray-700 rounded-lg px-4 py-2 hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-gray-400 dark:focus-visible:ring-offset-gray-900"
          >
            {t('results.print')}
          </button>
          {inputs && (
            <button
              onClick={handleCompareAll}
              disabled={allPrefsLoading}
              aria-label={allPrefsLoading ? t('aria.loading') : t('results.compare_all')}
              className="inline-flex items-center justify-center min-w-[130px] min-h-[38px] text-sm border dark:border-gray-700 rounded-lg px-4 py-2 hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-gray-400 dark:focus-visible:ring-offset-gray-900"
            >
              {allPrefsLoading ? (
                <svg aria-hidden="true" className="animate-spin h-4 w-4 text-gray-500 dark:text-gray-400" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                </svg>
              ) : (
                t('results.compare_all')
              )}
            </button>
          )}
          <Link href="/simulate" className="inline-flex items-center justify-center min-h-[38px] text-sm border dark:border-gray-700 rounded-lg px-4 py-2 hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-gray-400 dark:focus-visible:ring-offset-gray-900">
            {t('results.new')}
          </Link>
        </div>
      </div>

      <section className="mb-8">
        <h2 className="text-lg font-semibold mb-3">{t('results.optimal_plan')}</h2>
        <p className="text-sm text-gray-500 dark:text-gray-400 mb-4">
          {result.country} · {result.profile_quality} {t('results.profile_suffix')} · {prefLabel}
        </p>
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
          <StatCard label={t('results.property_price')} value={fmtMoney(result.property_price)} />
          <StatCard label={t('results.down_payment')} value={fmtMoney(result.down_payment)} />
          <StatCard label={t('results.loan_principal')} value={fmtMoney(result.loan_principal)} />
          <StatCard label={t('results.duration')} value={`${result.loan_duration_months} ${t('stats.months')}`} />
          <StatCard label={t('results.monthly_installment')} value={fmtMoney(plan.monthly_installment)} />
          <StatCard label={t('results.interest_rate')} value={`${(parseFloat(plan.annual_interest_rate) * 100).toFixed(2)}%`} />
          <StatCard label={t('results.apr')} value={`${(parseFloat(plan.effective_annual_rate) * 100).toFixed(2)}%`} />
          <StatCard label={t('results.ltv')} value={`${(parseFloat(result.ltv_ratio) * 100).toFixed(1)}%`} />
          {dtiPct !== null && (
            <StatCard label={t('results.dti')} value={`${dtiPct.toFixed(1)}%`} />
          )}
          <StatCard label={t('results.total_interest')} value={fmtMoney(plan.total_interest_paid)} />
          <StatCard label={t('results.total_insurance')} value={fmtMoney(plan.total_insurance_paid)} />
          <StatCard label={t('results.total_cost')} value={fmtMoney(plan.total_cost_of_credit)} />
        </div>
      </section>

      {inputs && (
        <WhatIfPanel original={data} originalRequest={inputs} currency={c} />
      )}

      <EarlyRepaymentPanel result={result} currency={c} />
      <RefinancingBreakEvenPanel result={result} currency={c} />
      <OpportunityCostPanel result={result} currency={c} />
      <PurchaseTaxPanel result={result} currency={c} />

      {inputs && (
        <SweetSpotHeatmap result={result} inputs={inputs} currency={c} />
      )}

      {allPrefsError && (
        <p className="text-sm text-red-600 dark:text-red-400 mb-4">{allPrefsError}</p>
      )}

      {allPrefs && (
        <section className="mb-8">
          <h2 className="text-lg font-semibold mb-3">{t('results.all_prefs_title')}</h2>
          <div className="flex gap-1 mb-4 flex-wrap">
            {OPTIMIZATION_PREFERENCES.map(pref => {
              const prefKey = PREFERENCE_LABEL_KEY[pref]
              const label = prefKey ? t(prefKey) : pref.replace(/_/g, ' ')
              const isNull = allPrefs.results[pref] === null
              return (
                <button
                  key={pref}
                  onClick={() => setActiveTab(pref)}
                  className={`px-3 py-1.5 text-sm rounded-lg border transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-gray-400 dark:focus-visible:ring-offset-gray-900 ${
                    activeTab === pref
                      ? 'bg-black text-white dark:bg-white dark:text-black border-black dark:border-white'
                      : 'border-gray-300 dark:border-gray-600 hover:bg-gray-50 dark:hover:bg-gray-800'
                  } ${isNull ? 'opacity-40 cursor-not-allowed' : ''}`}
                  disabled={isNull}
                >
                  {label}
                </button>
              )
            })}
          </div>
          {(() => {
            const r = allPrefs.results[activeTab] as OptimizedResult | null
            if (!r) {
              return <p className="text-sm text-gray-500 dark:text-gray-400">{t('results.all_prefs_error')}</p>
            }
            const rc = r.currency || c
            return (
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
                <StatCard label={t('results.down_payment')} value={fmtMoney(r.down_payment, rc)} />
                <StatCard label={t('results.loan_principal')} value={fmtMoney(r.loan_principal, rc)} />
                <StatCard label={t('results.duration')} value={`${r.loan_duration_months} ${t('stats.months')}`} />
                <StatCard label={t('results.monthly_installment')} value={fmtMoney(r.plan.monthly_installment, rc)} />
                <StatCard label={t('results.interest_rate')} value={`${(parseFloat(r.plan.annual_interest_rate) * 100).toFixed(2)}%`} />
                <StatCard label={t('results.total_cost')} value={fmtMoney(r.plan.total_cost_of_credit, rc)} />
              </div>
            )
          })()}
        </section>
      )}

      {sweet_spot && sweet_spot.milestones.length > 0 && (
        <section className="mb-8">
          <h2 className="text-lg font-semibold mb-1">{t('results.sweet_spot_title')}</h2>
          <p className="text-sm text-gray-500 dark:text-gray-400 mb-3">{sweet_spot.sweet_spot_reason}</p>
          {sweet_spot.reserve_warning && (
            <p className="text-sm text-amber-600 dark:text-amber-400 mb-3">{sweet_spot.reserve_warning}</p>
          )}
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 mb-4">
            <StatCard label={t('sweet.marginal_saving')} value={fmtMoney(sweet_spot.marginal_saving_per_1k)} />
            <StatCard label={t('sweet.effective_yield')} value={`${(parseFloat(sweet_spot.effective_annual_yield) * 100).toFixed(2)}%`} />
            {sweet_spot.rate_floor_down_payment && (
              <StatCard label={t('sweet.rate_floor_dp')} value={fmtMoney(sweet_spot.rate_floor_down_payment)} />
            )}
          </div>
          <div className="overflow-x-auto rounded-lg border dark:border-gray-700 text-sm">
            <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
              <thead className="bg-gray-50 dark:bg-gray-800">
                <tr>
                  {(
                    [
                      'sweet.down_payment',
                      'sweet.label',
                      'sweet.monthly',
                      'sweet.total_cost',
                      'sweet.net_saving',
                      'sweet.ltv',
                      'sweet.rate',
                    ] as TranslationKey[]
                  ).map(k => (
                    <th key={k} className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400 whitespace-nowrap">{t(k)}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {sweet_spot.milestones.map((m, i) => {
                  const prevCost = i > 0 ? parseFloat(sweet_spot.milestones[i - 1].plan.total_cost_of_credit) : null
                  const curCost = parseFloat(m.plan.total_cost_of_credit)
                  const savingVsPrev = prevCost !== null ? prevCost - curCost : null
                  return (
                    <tr
                      key={i}
                      className={
                        m.is_sweet_spot
                          ? 'bg-green-50/70 dark:bg-green-950/30 font-medium'
                          : 'hover:bg-gray-50 dark:hover:bg-gray-800'
                      }
                    >
                      <td className="px-3 py-2 font-medium">{fmtMoney(m.down_payment)}</td>
                      <td className="px-3 py-2 text-gray-500 dark:text-gray-400">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span>{m.label}</span>
                          {m.is_sweet_spot && (
                            <span className="text-[11px] px-1.5 py-0.5 rounded bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200">
                              {t('sweet.badge_sweet')}
                            </span>
                          )}
                          {m.is_rate_floor && (
                            <span className="text-[11px] px-1.5 py-0.5 rounded bg-blue-100 text-blue-800 dark:bg-blue-900 dark:text-blue-200">
                              {t('sweet.badge_rate_floor')}
                            </span>
                          )}
                          {m.is_user_choice && (
                            <span className="text-[11px] px-1.5 py-0.5 rounded bg-gray-200 text-gray-800 dark:bg-gray-700 dark:text-gray-200">
                              {t('sweet.badge_user_choice')}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-3 py-2">{fmtMoney(m.plan.monthly_installment)}</td>
                      <td className="px-3 py-2">{fmtMoney(m.plan.total_cost_of_credit)}</td>
                      <td className="px-3 py-2 text-green-600 dark:text-green-400">
                        {savingVsPrev === null ? '—' : fmtMoney(savingVsPrev)}
                      </td>
                      <td className="px-3 py-2">{(parseFloat(m.ltv_ratio) * 100).toFixed(1)}%</td>
                      <td className="px-3 py-2">{(parseFloat(m.effective_rate) * 100).toFixed(2)}%</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {sweet_spot.tier_economics.length > 0 && (
            <details className="mt-4 border dark:border-gray-700 rounded-lg px-4 py-3">
              <summary className="text-sm font-medium cursor-pointer text-gray-600 dark:text-gray-400 hover:text-gray-900 dark:hover:text-gray-100 select-none">
                {t('sweet.tier_economics_title')}
              </summary>
              <div className="mt-3 overflow-x-auto rounded-lg border dark:border-gray-700 text-xs">
                <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
                  <thead className="bg-gray-50 dark:bg-gray-800">
                    <tr>
                      <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">{t('sweet.tier_range')}</th>
                      <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">{t('sweet.rate')}</th>
                      <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">{t('sweet.tier_delta')}</th>
                      <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">{t('sweet.tier_saving')}</th>
                      <th className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400">{t('sweet.tier_yield')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                    {sweet_spot.tier_economics.map((tier, idx) => (
                      <tr key={idx} className={tier.is_best_tier ? 'bg-green-50/70 dark:bg-green-950/30 font-medium' : ''}>
                        <td className="px-3 py-1.5">{tier.ltv_range}</td>
                        <td className="px-3 py-1.5">{(parseFloat(tier.effective_rate) * 100).toFixed(2)}%</td>
                        <td className="px-3 py-1.5">{tier.rate_delta_label}</td>
                        <td className="px-3 py-1.5">{fmtMoney(tier.saving_per_1k)}</td>
                        <td className="px-3 py-1.5">{(parseFloat(tier.annual_yield) * 100).toFixed(2)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          )}
        </section>
      )}

      {schedule && schedule.length > 0 && (
        <section>
          <div className="flex items-center justify-between mb-2">
            <span />
            <button
              onClick={() => exportScheduleToCsv(schedule, c)}
              className="text-sm border dark:border-gray-700 rounded-lg px-4 py-2 hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-gray-400 dark:focus-visible:ring-offset-gray-900"
            >
              {t('results.export_csv')}
            </button>
          </div>
          <LoanChart rows={schedule} />
          <AmortizationTable rows={schedule} />
        </section>
      )}
    </main>
    </CurrencyDisplayProvider>
  )
}
