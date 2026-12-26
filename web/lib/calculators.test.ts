import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  computeBreakEven,
  computeProjection,
  computePurchaseTax,
  computeRepayment,
  fmtCurrency,
  resolveCurrencyLabel,
} from './calculators.ts'

describe('fmtCurrency', () => {
  it('formats monetary values with currency prefix and two decimals', () => {
    assert.equal(fmtCurrency(1407.7, '€'), '€1,407.70')
    assert.equal(fmtCurrency(0, '$'), '$0.00')
    assert.equal(fmtCurrency('1407.70', 'EUR'), '€1,407.70')
    assert.equal(fmtCurrency(1407.7, 'GBP'), '£1,407.70')
    assert.equal(fmtCurrency(1407.7, 'USD'), '$1,407.70')
    assert.equal(fmtCurrency(1407.7, 'CHF'), 'CHF 1,407.70')
    assert.equal(fmtCurrency(1407.7, 'EUR', { display: 'code' }), 'EUR 1,407.70')
    assert.equal(fmtCurrency(1407.7, '€', { display: 'code' }), 'EUR 1,407.70')
    assert.equal(fmtCurrency(1407.7, 'EUR', { decimals: 0 }), '€1,408')
  })

  it('resolves currency labels in symbol and code modes', () => {
    assert.equal(resolveCurrencyLabel('EUR'), '€')
    assert.equal(resolveCurrencyLabel('GBP'), '£')
    assert.equal(resolveCurrencyLabel('USD', 'code'), 'USD')
    assert.equal(resolveCurrencyLabel('', 'symbol'), '€')
    assert.equal(resolveCurrencyLabel('', 'code'), 'EUR')
  })
})

describe('computeRepayment', () => {
  const principal = 200_000
  const annualRate = 0.036
  const insuranceRate = 0.003
  const duration = 240
  const monthlyRate = annualRate / 12
  const emi = (principal * monthlyRate) / (1 - Math.pow(1 + monthlyRate, -duration))

  it('reduces total duration and saves interest for a mid-loan lump sum', () => {
    const res = computeRepayment(principal, annualRate, insuranceRate, duration, emi, 24, 20_000)
    assert.ok(res)
    assert.ok(res.monthsSaved > 0)
    assert.ok(res.interestSaved > 0)
    assert.equal(res.newTotalMonths + res.monthsSaved, duration)
    assert.ok(res.newTotalInterest < res.originalTotalInterest)
    assert.equal(res.revisedSchedule.length, res.newTotalMonths)
  })

  it('pays off immediately when lump sum exceeds remaining balance', () => {
    const res = computeRepayment(principal, annualRate, insuranceRate, duration, emi, 12, 500_000)
    assert.ok(res)
    assert.equal(res.newTotalMonths, 12)
    assert.equal(res.monthsSaved, duration - 12)
    assert.ok(res.interestSaved > 0)
    assert.equal(res.revisedSchedule.length, 12)
  })

  it('returns null when EMI does not cover first-month interest (degenerate)', () => {
    const res = computeRepayment(principal, annualRate, insuranceRate, duration, 100, 12, 10_000)
    assert.equal(res, null)
  })

  it('returns null for out-of-range inputs', () => {
    assert.equal(computeRepayment(principal, annualRate, insuranceRate, duration, emi, 0, 10_000), null)
    assert.equal(computeRepayment(principal, annualRate, insuranceRate, duration, emi, duration, 10_000), null)
    assert.equal(computeRepayment(principal, annualRate, insuranceRate, duration, emi, 12, 0), null)
  })
})

describe('computeBreakEven', () => {
  const principal = 250_000
  const origRate = 0.045
  const duration = 240
  const r = origRate / 12
  const origEmi = (principal * r) / (1 - Math.pow(1 + r, -duration))

  it('computes monthly savings, break-even month, and positive interest savings', () => {
    const res = computeBreakEven(principal, origRate, 0.035, duration, origEmi, 3_000)
    assert.ok(res)
    assert.ok(res.monthlySavings > 0)
    assert.ok(res.interestSaved > 0)
    assert.equal(res.breakEvenMonth, Math.ceil(3_000 / res.monthlySavings))
    assert.equal(res.tableRows.length, duration)
    const marked = res.tableRows.filter((row) => row.isBreakEven)
    assert.equal(marked.length, 1)
    assert.equal(marked[0].month, res.breakEvenMonth)
  })

  it('returns null breakEvenMonth when closing costs exceed lifetime savings', () => {
    const res = computeBreakEven(principal, origRate, 0.044, duration, origEmi, 500_000)
    assert.ok(res)
    assert.equal(res.breakEvenMonth, null)
  })

  it('supports refinancing to 0% interest rate', () => {
    const res = computeBreakEven(120_000, 0.03, 0, 120, 1158.73, 1_000)
    assert.ok(res)
    assert.equal(res.newEmi, 1_000)
    assert.equal(res.newTotalInterest, 0)
  })

  it('returns null when new rate is not strictly lower than original rate', () => {
    assert.equal(computeBreakEven(principal, origRate, origRate, duration, origEmi, 0), null)
    assert.equal(computeBreakEven(principal, origRate, 0.05, duration, origEmi, 0), null)
  })
})

describe('computeProjection', () => {
  it('compounds annually for whole-year durations', () => {
    const res = computeProjection(50_000, 0.05, 120)
    assert.equal(res.rows.length, 10)
    assert.equal(res.rows[0].label, '1')
    assert.ok(Math.abs(res.futureValue - 50_000 * Math.pow(1.05, 10)) < 1e-6)
    assert.ok(Math.abs(res.investmentGain - (res.futureValue - 50_000)) < 1e-6)
  })

  it('appends a final partial-year row when duration is not a multiple of 12', () => {
    const res = computeProjection(10_000, 0.06, 30)
    assert.equal(res.rows.length, 3) // years 1, 2, plus "30 mo"
    assert.equal(res.rows[2].label, '30 mo')
    assert.equal(res.rows[2].value, res.futureValue)
  })
})

describe('computePurchaseTax', () => {
  it('computes each component and the totals, keeping the labels', () => {
    const res = computePurchaseTax(300_000, [
      { name: 'Registration tax', rate: 0.1 },
      { name: 'Notary fees', rate: 0.025 },
    ])
    assert.deepEqual(res.rows.map((r) => [r.name, r.amount]), [
      ['Registration tax', 30_000],
      ['Notary fees', 7_500],
    ])
    assert.equal(res.totalRate, 0.125)
    assert.equal(res.totalAmount, 37_500)
  })

  it('returns zero totals without components', () => {
    assert.deepEqual(computePurchaseTax(300_000, []), { rows: [], totalRate: 0, totalAmount: 0 })
  })

  it('scales component breakdown when actualTotalAmount overrides the profile rate', () => {
    const res = computePurchaseTax(
      300_000,
      [
        { name: 'Transfer tax', rate: 0.06 },
        { name: 'Notary fees', rate: 0.015 },
      ],
      15_000,
    )
    assert.equal(res.totalAmount, 15_000)
    assert.ok(Math.abs(res.totalRate - 0.05) < 1e-9)
    assert.ok(Math.abs(res.rows[0].amount - 12_000) < 1e-6)
    assert.ok(Math.abs(res.rows[1].amount - 3_000) < 1e-6)
  })

  it('handles zero actualTotalAmount override cleanly', () => {
    const res = computePurchaseTax(300_000, [{ name: 'Transfer tax', rate: 0.075 }], 0)
    assert.equal(res.totalAmount, 0)
    assert.equal(res.totalRate, 0)
    assert.equal(res.rows[0].amount, 0)
  })
})
