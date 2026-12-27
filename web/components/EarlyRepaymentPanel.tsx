'use client'

import { useState, useId } from 'react'
import { OptimizedResult } from '@/lib/api'
import { computeRepayment, type RepaymentSummary } from '@/lib/calculators'
import { useFmtCurrency } from '@/lib/currencyDisplay'
import { useI18n } from '@/lib/i18n'
import { PANEL_INPUT_CLASS, PanelStat } from '@/components/PanelStat'

interface Props {
  result: OptimizedResult
  currency: string
}

export default function EarlyRepaymentPanel({ result, currency }: Props) {
  const { t } = useI18n()
  const fmtCurrency = useFmtCurrency()
  const c = currency

  // parseFloat is intentional: this is display-only math with no round-trip to the backend.
  // Sub-cent precision loss on typical mortgage amounts (< €1 M, rates 3–6 %) is negligible.
  const principal = parseFloat(result.loan_principal)
  const annualRate = parseFloat(result.plan.annual_interest_rate)
  const annualInsuranceRate = parseFloat(result.plan.annual_insurance_rate)
  const durationMonths = result.loan_duration_months
  const emi = parseFloat(result.plan.monthly_emi)

  const [month, setMonth] = useState('')
  const [lumpSum, setLumpSum] = useState('')
  const [showSchedule, setShowSchedule] = useState(false)
  const [summary, setSummary] = useState<RepaymentSummary | null>(null)
  const [error, setError] = useState<string | null>(null)
  const contentId = useId()

  function handleCompute() {
    setError(null)
    setSummary(null)

    const m = parseInt(month, 10)
    const ls = parseFloat(lumpSum)

    if (!m || m < 1 || m >= durationMonths) {
      setError(`${t('early.error_month')} (1 – ${durationMonths - 1})`)
      return
    }
    if (!ls || ls <= 0) {
      setError(t('early.error_amount'))
      return
    }

    const result_ = computeRepayment(principal, annualRate, annualInsuranceRate, durationMonths, emi, m, ls)
    if (!result_) {
      setError(t('early.error_generic'))
      return
    }
    setSummary(result_)
  }

  return (
    <section className="mb-8 border dark:border-gray-700 rounded-xl p-5">
      <h2 className="text-lg font-semibold mb-1">{t('early.title')}</h2>
      <p className="text-sm text-gray-500 dark:text-gray-400 mb-4">{t('early.subtitle')}</p>

      <div className="flex flex-wrap gap-3 mb-4">
        <div className="flex-1 min-w-[140px]">
          <label htmlFor="early-month" className="block text-xs text-gray-500 dark:text-gray-400 mb-1">{t('early.month_label')}</label>
          <input
            id="early-month"
            type="number"
            min={1}
            max={durationMonths - 1}
            value={month}
            onChange={e => setMonth(e.target.value)}
            placeholder={`1 – ${durationMonths - 1}`}
            className={PANEL_INPUT_CLASS}
          />
        </div>
        <div className="flex-1 min-w-[180px]">
          <label htmlFor="early-lump-sum" className="block text-xs text-gray-500 dark:text-gray-400 mb-1">{t('early.amount_label')} ({c})</label>
          <input
            id="early-lump-sum"
            type="number"
            min={1}
            value={lumpSum}
            onChange={e => setLumpSum(e.target.value)}
            placeholder="10 000"
            className={PANEL_INPUT_CLASS}
          />
        </div>
        <div className="flex items-end">
          <button
            onClick={handleCompute}
            className="px-5 py-2 text-sm rounded-lg bg-black text-white dark:bg-white dark:text-black hover:bg-gray-800 dark:hover:bg-gray-200 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-black dark:focus-visible:ring-white dark:focus-visible:ring-offset-gray-900"
          >
            {t('early.compute')}
          </button>
        </div>
      </div>

      {error && <p className="text-sm text-red-600 dark:text-red-400 mb-3">{error}</p>}

      {summary && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 mb-4">
            <PanelStat label={t('early.balance_at_lump')} value={fmtCurrency(summary.balanceAtLumpSum, c)} />
            <PanelStat label={t('early.new_duration')} value={`${summary.newTotalMonths} ${t('stats.months')}`} />
            <PanelStat label={t('early.months_saved')} value={`${summary.monthsSaved} ${t('stats.months')}`} highlight={summary.monthsSaved > 0} />
            <PanelStat label={t('early.orig_interest')} value={fmtCurrency(summary.originalTotalInterest, c)} />
            <PanelStat label={t('early.new_interest')} value={fmtCurrency(summary.newTotalInterest, c)} />
            <PanelStat label={t('early.interest_saved')} value={fmtCurrency(summary.interestSaved, c)} highlight={summary.interestSaved > 0} />
          </div>

          <button
            onClick={() => setShowSchedule(s => !s)}
            aria-expanded={showSchedule}
            aria-controls={contentId}
            className="text-sm text-gray-500 dark:text-gray-400 underline mb-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gray-400 rounded"
          >
            {showSchedule ? t('early.hide_schedule') : t('early.show_schedule')}
          </button>

          {showSchedule && (
            <div id={contentId} className="overflow-x-auto rounded-lg border dark:border-gray-700 text-xs max-h-80 overflow-y-auto">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
                <thead className="bg-gray-50 dark:bg-gray-800 sticky top-0">
                  <tr>
                    {(['early.col_period', 'early.col_balance', 'early.col_interest', 'early.col_principal', 'early.col_installment'] as const).map(k => (
                      <th key={k} className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400 whitespace-nowrap">{t(k)}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {summary.revisedSchedule.map((row, i) => {
                    const isLumpSumRow = row.period === parseInt(month, 10)
                    return (
                      <tr key={i} className={isLumpSumRow ? 'bg-blue-50 dark:bg-blue-900/20' : 'hover:bg-gray-50 dark:hover:bg-gray-800'}>
                        <td className="px-3 py-1.5 font-medium">{row.period}{isLumpSumRow ? ' ★' : ''}</td>
                        <td className="px-3 py-1.5">{fmtCurrency(row.balance, c)}</td>
                        <td className="px-3 py-1.5">{fmtCurrency(row.interest, c)}</td>
                        <td className="px-3 py-1.5">{fmtCurrency(row.principal, c)}</td>
                        <td className="px-3 py-1.5">{fmtCurrency(row.installment, c)}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  )
}
