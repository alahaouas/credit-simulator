'use client'

import { createContext, useContext } from 'react'
import { fmtCurrency } from './calculators'
import { DEFAULT_CURRENCY_DISPLAY, type CurrencyDisplay } from './constants'

const CurrencyDisplayContext = createContext<CurrencyDisplay>(DEFAULT_CURRENCY_DISPLAY)

/** Makes the user's symbol/code preference available to every panel on the page. */
export const CurrencyDisplayProvider = CurrencyDisplayContext.Provider

export function useCurrencyDisplay(): CurrencyDisplay {
  return useContext(CurrencyDisplayContext)
}

/** `fmtCurrency` with the user's symbol/code preference applied. */
export function useFmtCurrency() {
  const display = useCurrencyDisplay()
  return (val: number | string, currency: string, options?: { decimals?: number }) =>
    fmtCurrency(val, currency, { ...options, display })
}
