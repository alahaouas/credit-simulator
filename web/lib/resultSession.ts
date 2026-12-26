import type { SimulateRequest, SimulateResponse } from './api'
import {
  SESSION_ALL_PREFS_KEY,
  SESSION_HEATMAP_KEY,
  SESSION_INPUTS_KEY,
  SESSION_RESULT_KEY,
} from './constants'

/**
 * Hand a simulation over to /results. The heatmap and the preference comparison
 * are derived from the previous simulation, so they must not outlive it.
 */
export function storeResultSession(result: SimulateResponse, inputs: SimulateRequest | null) {
  sessionStorage.setItem(SESSION_RESULT_KEY, JSON.stringify(result))
  if (inputs) {
    sessionStorage.setItem(SESSION_INPUTS_KEY, JSON.stringify(inputs))
  } else {
    sessionStorage.removeItem(SESSION_INPUTS_KEY)
  }
  sessionStorage.removeItem(SESSION_ALL_PREFS_KEY)
  sessionStorage.removeItem(SESSION_HEATMAP_KEY)
}
