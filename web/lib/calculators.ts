/**
 * Pure client-side financial calculation helpers for the results panels.
 *
 * Extracted from EarlyRepaymentPanel, RefinancingBreakEvenPanel,
 * OpportunityCostPanel, and PurchaseTaxPanel so the math can be unit-tested
 * independently of React.
 *
 * Note: parseFloat / number arithmetic is intentional here — these are
 * display-only what-if projections with no round-trip to the backend.
 */

export interface RevisedRow {
  period: number
  balance: number
  interest: number
  principal: number
  installment: number
}

export interface RepaymentSummary {
  balanceAtLumpSum: number
  newTotalMonths: number
  monthsSaved: number
  originalTotalInterest: number
  newTotalInterest: number
  interestSaved: number
  revisedSchedule: RevisedRow[]
}

export interface BreakEvenRow {
  month: number
  cumulativeSavings: number
  netGain: number
  isBreakEven: boolean
}

export interface BreakEvenSummary {
  newEmi: number
  monthlySavings: number
  breakEvenMonth: number | null
  remainingMonths: number
  origRemainingInterest: number
  newTotalInterest: number
  interestSaved: number
  tableRows: BreakEvenRow[]
}

export interface ProjectionRow {
  label: string
  value: number
  growth: number
}

export interface Projection {
  futureValue: number
  investmentGain: number
  rows: ProjectionRow[]
}

const CURRENCY_SYMBOLS: Record<string, string> = {
  EUR: '€',
  GBP: '£',
  USD: '$',
}

const SYMBOL_TO_CODE: Record<string, string> = {
  '€': 'EUR',
  '£': 'GBP',
  '$': 'USD',
}

export function resolveCurrencyLabel(
  currency: string,
  display: 'symbol' | 'code' = 'symbol',
): string {
  const trimmed = currency.trim()
  if (!trimmed) return display === 'code' ? 'EUR' : '€'
  if (display === 'code') {
    return SYMBOL_TO_CODE[trimmed] ?? trimmed.toUpperCase()
  }
  return CURRENCY_SYMBOLS[trimmed.toUpperCase()] ?? trimmed
}

export function fmtCurrency(
  val: number | string,
  currency: string,
  options?: { display?: 'symbol' | 'code'; decimals?: number },
): string {
  const num = typeof val === 'string' ? parseFloat(val) : val
  const decimals = options?.decimals ?? 2
  const formatted = num.toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  })
  const label = resolveCurrencyLabel(currency, options?.display ?? 'symbol')
  return /^[A-Z]{2,}$/.test(label) ? `${label} ${formatted}` : `${label}${formatted}`
}

function computeRemainingInterest(
  balance: number,
  monthlyRate: number,
  emi: number,
  months: number,
): number {
  let total = 0
  for (let m = 0; m < months && balance > 0.005; m++) {
    const interest = balance * monthlyRate
    if (emi <= interest) break
    total += interest
    balance -= emi - interest
  }
  return total
}

export function computeRepayment(
  principal: number,
  annualRate: number,
  annualInsuranceRate: number,
  durationMonths: number,
  emi: number,
  lumpSumMonth: number,
  lumpSumAmount: number,
): RepaymentSummary | null {
  if (
    principal <= 0 ||
    annualRate < 0 ||
    annualInsuranceRate < 0 ||
    durationMonths <= 0 ||
    emi <= 0 ||
    lumpSumMonth < 1 ||
    lumpSumMonth >= durationMonths ||
    lumpSumAmount <= 0
  ) {
    return null
  }

  const monthlyRate = annualRate / 12
  const monthlyInsurance = (principal * annualInsuranceRate) / 12

  // Walk the schedule to find the balance just before lump-sum month
  let balance = principal
  let originalInterest = 0
  const preRows: RevisedRow[] = []

  for (let m = 1; m <= Math.min(lumpSumMonth, durationMonths); m++) {
    const interest = balance * monthlyRate
    const principalPaid = emi - interest
    if (principalPaid <= 0) return null // degenerate: EMI too small
    originalInterest += interest
    preRows.push({
      period: m,
      balance,
      interest,
      principal: principalPaid,
      installment: emi + monthlyInsurance,
    })
    balance -= principalPaid
  }

  if (balance <= 0) return null // already paid off before lump-sum month

  const balanceAtLumpSum = balance
  balance = Math.max(0, balance - lumpSumAmount)

  if (balance === 0) {
    const originalRemaining = computeRemainingInterest(
      balanceAtLumpSum,
      monthlyRate,
      emi,
      durationMonths - lumpSumMonth,
    )
    return {
      balanceAtLumpSum,
      newTotalMonths: lumpSumMonth,
      monthsSaved: durationMonths - lumpSumMonth,
      originalTotalInterest: originalInterest + originalRemaining,
      newTotalInterest: originalInterest,
      interestSaved: originalRemaining,
      revisedSchedule: preRows,
    }
  }

  // Continue with same EMI until paid off
  const postRows: RevisedRow[] = []
  let newInterest = 0
  let remaining = 0
  const MAX_MONTHS = durationMonths * 2

  while (balance > 0.005 && remaining < MAX_MONTHS) {
    const interest = balance * monthlyRate
    if (emi <= interest) return null // EMI too small to ever pay off
    const principalPaid = Math.min(emi - interest, balance)
    newInterest += interest
    remaining++
    postRows.push({
      period: lumpSumMonth + remaining,
      balance,
      interest,
      principal: principalPaid,
      installment: principalPaid + interest + monthlyInsurance,
    })
    balance -= principalPaid
  }

  const originalRemaining = computeRemainingInterest(
    balanceAtLumpSum,
    monthlyRate,
    emi,
    durationMonths - lumpSumMonth,
  )

  return {
    balanceAtLumpSum,
    newTotalMonths: lumpSumMonth + remaining,
    monthsSaved: durationMonths - (lumpSumMonth + remaining),
    originalTotalInterest: originalInterest + originalRemaining,
    newTotalInterest: originalInterest + newInterest,
    interestSaved: originalRemaining - newInterest,
    revisedSchedule: [...preRows, ...postRows],
  }
}

export function computeBreakEven(
  principal: number,
  originalAnnualRate: number,
  newAnnualRate: number,
  durationMonths: number,
  originalEmi: number,
  closingCosts: number,
): BreakEvenSummary | null {
  if (
    principal <= 0 ||
    originalAnnualRate <= 0 ||
    newAnnualRate < 0 ||
    newAnnualRate >= originalAnnualRate ||
    durationMonths <= 0 ||
    originalEmi <= 0 ||
    closingCosts < 0
  ) {
    return null
  }

  const newMonthlyRate = newAnnualRate / 12

  const newEmi =
    newMonthlyRate === 0
      ? principal / durationMonths
      : (principal * newMonthlyRate) / (1 - Math.pow(1 + newMonthlyRate, -durationMonths))

  const monthlySavings = originalEmi - newEmi
  if (monthlySavings <= 0) return null

  const origMonthlyRate = originalAnnualRate / 12
  const origRemainingInterest = computeRemainingInterest(
    principal,
    origMonthlyRate,
    originalEmi,
    durationMonths,
  )
  const newTotalInterest = computeRemainingInterest(
    principal,
    newMonthlyRate,
    newEmi,
    durationMonths,
  )

  let breakEvenMonth: number | null = null
  const tableRows: BreakEvenRow[] = []
  for (let m = 1; m <= durationMonths; m++) {
    const cumulativeSavings = monthlySavings * m
    const netGain = cumulativeSavings - closingCosts
    const isBreakEven = netGain >= 0 && breakEvenMonth === null
    if (isBreakEven) breakEvenMonth = m
    tableRows.push({
      month: m,
      cumulativeSavings,
      netGain,
      isBreakEven: netGain >= 0 && m === breakEvenMonth,
    })
  }

  return {
    newEmi,
    monthlySavings,
    breakEvenMonth,
    remainingMonths: durationMonths,
    origRemainingInterest,
    newTotalInterest,
    interestSaved: origRemainingInterest - newTotalInterest,
    tableRows,
  }
}

export function computeProjection(
  downPayment: number,
  annualRate: number,
  durationMonths: number,
): Projection {
  const durationYears = durationMonths / 12
  const futureValue = downPayment * Math.pow(1 + annualRate, durationYears)

  const rows: ProjectionRow[] = []
  const fullYears = Math.floor(durationYears)
  for (let y = 1; y <= fullYears; y++) {
    const value = downPayment * Math.pow(1 + annualRate, y)
    rows.push({ label: `${y}`, value, growth: value - downPayment })
  }
  if (durationMonths % 12 !== 0) {
    rows.push({
      label: `${durationMonths} mo`,
      value: futureValue,
      growth: futureValue - downPayment,
    })
  }

  return {
    futureValue,
    investmentGain: futureValue - downPayment,
    rows,
  }
}

/** Amount of each purchase-cost component, and the totals. Rates are fractions of the price. */
export function computePurchaseTax<T extends { rate: number }>(
  propertyPrice: number,
  components: T[],
  actualTotalAmount?: number,
): { rows: (T & { amount: number })[]; totalRate: number; totalAmount: number } {
  const baseTotalRate = components.reduce((sum, c) => sum + c.rate, 0)
  const baseTotalAmount = propertyPrice * baseTotalRate
  const useOverride =
    actualTotalAmount !== undefined &&
    Number.isFinite(actualTotalAmount) &&
    actualTotalAmount >= 0 &&
    Math.abs(actualTotalAmount - baseTotalAmount) > 0.005

  if (useOverride) {
    const scale = baseTotalAmount > 0 ? actualTotalAmount / baseTotalAmount : 0
    const rows = components.map(c => ({
      ...c,
      rate: c.rate * scale,
      amount: propertyPrice * c.rate * scale,
    }))
    return {
      rows,
      totalRate: propertyPrice > 0 ? actualTotalAmount / propertyPrice : 0,
      totalAmount: actualTotalAmount,
    }
  }

  const rows = components.map(c => ({ ...c, amount: propertyPrice * c.rate }))
  return {
    rows,
    totalRate: baseTotalRate,
    totalAmount: baseTotalAmount,
  }
}
