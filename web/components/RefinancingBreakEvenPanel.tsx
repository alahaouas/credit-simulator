'use client'

import { useState, useId } from 'react'
import { OptimizedResult } from '@/lib/api'
import { computeBreakEven, type BreakEvenSummary } from '@/lib/calculators'
import { useFmtCurrency } from '@/lib/currencyDisplay'
import { useI18n } from '@/lib/i18n'
import { PANEL_INPUT_CLASS, PanelStat } from '@/components/PanelStat'

interface Props {
  result: OptimizedResult
  currency: string
}

export default function RefinancingBreakEvenPanel({ result, currency }: Props) {
  const { t } = useI18n()
  const fmtCurrency = useFmtCurrency()
  const c = currency

  const principal = parseFloat(result.loan_principal)
  const originalAnnualRate = parseFloat(result.plan.annual_interest_rate)
  const durationMonths = result.loan_duration_months
  const originalEmi = parseFloat(result.plan.monthly_emi)

  const [newRate, setNewRate] = useState('')
  const [closingCosts, setClosingCosts] = useState('')
  const [showTable, setShowTable] = useState(false)
  const [summary, setSummary] = useState<BreakEvenSummary | null>(null)
  const [error, setError] = useState<string | null>(null)
  const contentId = useId()

  function handleCompute() {
    setError(null)
    setSummary(null)

    const rate = parseFloat(newRate) / 100
    const costs = parseFloat(closingCosts)

    if (isNaN(rate) || rate <= 0 || rate >= originalAnnualRate) {
      setError(t('refi.error_rate'))
      return
    }
    if (isNaN(costs) || costs < 0) {
      setError(t('refi.error_costs'))
      return
    }

    const result_ = computeBreakEven(principal, originalAnnualRate, rate, durationMonths, originalEmi, costs)
    if (!result_) {
      setError(t('refi.no_savings'))
      return
    }
    setSummary(result_)
  }

  return (
    <section className="mb-8 border dark:border-gray-700 rounded-xl p-5">
      <h2 className="text-lg font-semibold mb-1">{t('refi.title')}</h2>
      <p className="text-sm text-gray-500 dark:text-gray-400 mb-4">{t('refi.subtitle')}</p>

      <div className="flex flex-wrap gap-3 mb-4">
        <div className="flex-1 min-w-[160px]">
          <label htmlFor="refi-rate" className="block text-xs text-gray-500 dark:text-gray-400 mb-1">
            {t('refi.new_rate_label')}
          </label>
          <input
            id="refi-rate"
            type="number"
            min={0.01}
            step={0.01}
            max={(originalAnnualRate * 100 - 0.01).toFixed(2)}
            value={newRate}
            onChange={e => setNewRate(e.target.value)}
            placeholder={`< ${(originalAnnualRate * 100).toFixed(2)}`}
            className={PANEL_INPUT_CLASS}
          />
        </div>
        <div className="flex-1 min-w-[180px]">
          <label htmlFor="refi-costs" className="block text-xs text-gray-500 dark:text-gray-400 mb-1">
            {t('refi.closing_costs_label')} ({c})
          </label>
          <input
            id="refi-costs"
            type="number"
            min={0}
            value={closingCosts}
            onChange={e => setClosingCosts(e.target.value)}
            placeholder="0"
            className={PANEL_INPUT_CLASS}
          />
        </div>
        <div className="flex items-end">
          <button
            onClick={handleCompute}
            className="px-5 py-2 text-sm rounded-lg bg-black text-white dark:bg-white dark:text-black hover:bg-gray-800 dark:hover:bg-gray-200 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-black dark:focus-visible:ring-white dark:focus-visible:ring-offset-gray-900"
          >
            {t('refi.compute')}
          </button>
        </div>
      </div>

      {error && <p className="text-sm text-red-600 dark:text-red-400 mb-3">{error}</p>}

      {summary && (
        <>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 mb-4">
            <PanelStat label={t('refi.new_emi')} value={fmtCurrency(summary.newEmi, c)} />
            <PanelStat label={t('refi.monthly_savings')} value={fmtCurrency(summary.monthlySavings, c)} highlight />
            <PanelStat
              label={t('refi.breakeven_month')}
              value={summary.breakEvenMonth != null ? `${summary.breakEvenMonth} ${t('stats.months')}` : t('refi.never')}
              highlight={summary.breakEvenMonth != null}
            />
            <PanelStat label={t('refi.orig_total_interest')} value={fmtCurrency(summary.origRemainingInterest, c)} />
            <PanelStat label={t('refi.new_total_interest')} value={fmtCurrency(summary.newTotalInterest, c)} />
            <PanelStat
              label={t('refi.interest_saved')}
              value={fmtCurrency(summary.interestSaved, c)}
              highlight={summary.interestSaved > 0}
            />
          </div>

          <button
            onClick={() => setShowTable(s => !s)}
            aria-expanded={showTable}
            aria-controls={contentId}
            className="text-sm text-gray-500 dark:text-gray-400 underline mb-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gray-400 rounded"
          >
            {showTable ? t('refi.hide_table') : t('refi.show_table')}
          </button>

          {showTable && (
            <div id={contentId} className="overflow-x-auto rounded-lg border dark:border-gray-700 text-xs max-h-80 overflow-y-auto">
              <table className="min-w-full divide-y divide-gray-200 dark:divide-gray-700">
                <thead className="bg-gray-50 dark:bg-gray-800 sticky top-0">
                  <tr>
                    {(['refi.col_month', 'refi.col_cumulative_savings', 'refi.col_net_gain', 'refi.col_breakeven'] as const).map(k => (
                      <th key={k} className="px-3 py-2 text-left font-medium text-gray-500 dark:text-gray-400 whitespace-nowrap">
                        {t(k)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {summary.tableRows.map((row, i) => (
                    <tr
                      key={i}
                      className={
                        row.isBreakEven
                          ? 'bg-green-50 dark:bg-green-900/20 font-semibold'
                          : 'hover:bg-gray-50 dark:hover:bg-gray-800'
                      }
                    >
                      <td className="px-3 py-1.5 font-medium">{row.month}{row.isBreakEven ? ' ★' : ''}</td>
                      <td className="px-3 py-1.5">{fmtCurrency(row.cumulativeSavings, c)}</td>
                      <td className={`px-3 py-1.5 ${row.netGain >= 0 ? 'text-green-600 dark:text-green-400' : 'text-red-500 dark:text-red-400'}`}>
                        {fmtCurrency(row.netGain, c)}
                      </td>
                      <td className="px-3 py-1.5">{row.isBreakEven ? '✓' : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  )
}
