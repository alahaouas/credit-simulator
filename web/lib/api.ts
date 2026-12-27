// All monetary/rate values are decimal strings to preserve precision.

export interface SimulateRequest {
  // Mandatory
  property_price: string
  monthly_net_income: string
  available_savings: string
  // Optional — property
  country?: string
  profile_quality?: 'average' | 'best'
  purchase_taxes?: string
  // Optional — rates
  annual_interest_rate?: string
  insurance_rate?: string
  min_down_payment_ratio?: string
  // Optional — duration
  max_loan_duration_months?: number
  fixed_loan_duration_months?: number
  // Optional — constraints
  max_debt_ratio?: string
  max_monthly_payment?: string
  preferred_down_payment?: string
  // Optional — behaviour
  optimization_preference?: string
  opportunity_cost_rate?: string
  // Optional — output
  include_schedule?: boolean
  include_sweet_spot?: boolean
}

export interface LoanPlan {
  loan_principal: string
  annual_interest_rate: string
  annual_insurance_rate: string
  loan_duration_months: number
  monthly_emi: string
  monthly_insurance: string
  monthly_installment: string
  monthly_interest_first: string
  total_interest_paid: string
  total_insurance_paid: string
  total_cost_of_credit: string
  total_repaid: string
  effective_annual_rate: string
}

export interface OptimizedResult {
  down_payment: string
  loan_principal: string
  loan_duration_months: number
  ltv_ratio: string
  country: string
  profile_quality: string
  currency: string
  monthly_net_income: string
  property_price: string
  purchase_taxes: string
  total_acquisition_cost: string
  optimization_preference: string
  parameters_source: Record<string, string>
  plan: LoanPlan
}

export interface SweetSpotMilestone {
  label: string
  down_payment: string
  loan_principal: string
  plan: LoanPlan
  ltv_ratio: string
  dti_ratio: string
  savings_remaining: string
  is_sweet_spot: boolean
  effective_rate: string
  is_rate_floor: boolean
  is_user_choice: boolean
}

export interface TierEconomics {
  ltv_range: string
  effective_rate: string
  rate_delta_label: string
  saving_per_1k: string
  annual_yield: string
  is_best_tier: boolean
}

export interface SweetSpotAnalysis {
  milestones: SweetSpotMilestone[]
  sweet_spot_reason: string
  reserve_warning: string
  duration_months: number
  marginal_saving_per_1k: string
  effective_annual_yield: string
  opportunity_cost_rate: string
  down_payment_is_efficient: boolean
  rate_floor_down_payment: string | null
  tier_economics: TierEconomics[]
  crossover_note: string
}

export interface AmortizationRow {
  period: number
  opening_balance: string
  monthly_installment: string
  principal_component: string
  interest_component: string
  insurance_component: string
  closing_balance: string
}

export interface SimulateResponse {
  result: OptimizedResult
  sweet_spot: SweetSpotAnalysis | null
  schedule: AmortizationRow[] | null
}

export interface SimulateAllResponse {
  results: Record<string, OptimizedResult | null>
}

export interface HeatmapCell {
  down_payment: string
  duration_months: number
  total_cost: string | null
  monthly_installment: string | null
}

export interface HeatmapResponse {
  cells: HeatmapCell[]
}

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
    this.name = 'ApiError'
  }
}

const API_TIMEOUT_MS = 30_000
// The ECB can take over 20 s to answer; keep this above ECB_TIMEOUT_SECONDS in config.py.
const RATE_REFRESH_TIMEOUT_MS = 45_000

interface ApiFetchOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  accessToken?: string
  expectNoContent?: boolean
  timeoutMs?: number
}

async function apiFetch<T>(path: string, opts: ApiFetchOptions = {}): Promise<T> {
  const headers: Record<string, string> = {}
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json'
  if (opts.accessToken) headers['Authorization'] = `Bearer ${opts.accessToken}`

  const res = await fetch(path, {
    method: opts.method ?? 'GET',
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    signal: typeof AbortSignal !== 'undefined' && 'timeout' in AbortSignal
      ? AbortSignal.timeout(opts.timeoutMs ?? API_TIMEOUT_MS)
      : undefined,
  })

  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new ApiError(res.status, err.detail ?? res.statusText)
  }

  if (opts.expectNoContent || res.status === 204) {
    return undefined as T
  }

  return res.json() as Promise<T>
}

export function simulate(
  body: SimulateRequest,
  accessToken?: string,
): Promise<SimulateResponse> {
  return apiFetch<SimulateResponse>('/api/simulate', { method: 'POST', body, accessToken })
}

export function simulateHeatmap(body: SimulateRequest): Promise<HeatmapResponse> {
  return apiFetch<HeatmapResponse>('/api/simulate/heatmap', { method: 'POST', body })
}

export function simulateAll(
  body: SimulateRequest,
  accessToken?: string,
): Promise<SimulateAllResponse> {
  return apiFetch<SimulateAllResponse>('/api/simulate/all', { method: 'POST', body, accessToken })
}

export interface SavedSimulation {
  id: string
  created_at: string
  inputs: SimulateRequest
  result: OptimizedResult
  name?: string | null
  tags?: string[] | null
  /** Null when the simulation is not shared, or when the link has expired. */
  share_token?: string | null
}

export interface SimulationsPage {
  items: SavedSimulation[]
  next_cursor: string | null
}

export function listSimulations(
  accessToken: string,
  params?: { search?: string; cursor?: string; limit?: number },
): Promise<SimulationsPage> {
  const qs = new URLSearchParams()
  if (params?.search) qs.set('search', params.search)
  if (params?.cursor) qs.set('cursor', params.cursor)
  if (params?.limit) qs.set('limit', String(params.limit))
  const qStr = qs.toString()
  return apiFetch<SimulationsPage>(`/api/simulations${qStr ? `?${qStr}` : ''}`, { accessToken })
}

export function updateSimulationMeta(
  id: string,
  meta: { name?: string | null; tags?: string[] },
  accessToken: string,
): Promise<SavedSimulation> {
  return apiFetch<SavedSimulation>(`/api/simulations/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: meta,
    accessToken,
  })
}

export function getSimulation(
  id: string,
  accessToken: string,
): Promise<{
  id: string
  created_at: string
  name?: string | null
  inputs: SimulateRequest
  result: OptimizedResult
  schedule?: AmortizationRow[] | null
}> {
  return apiFetch(`/api/simulations/${encodeURIComponent(id)}`, { accessToken })
}

export function deleteSimulation(id: string, accessToken: string): Promise<void> {
  return apiFetch<void>(`/api/simulations/${encodeURIComponent(id)}`, {
    method: 'DELETE',
    accessToken,
    expectNoContent: true,
  })
}

// --- Share tokens (A5) ---

export async function generateShareToken(id: string, accessToken: string): Promise<string> {
  const data = await apiFetch<{ share_token: string }>(
    `/api/simulations/${encodeURIComponent(id)}/share`,
    { method: 'POST', accessToken },
  )
  return data.share_token
}

export function revokeShareToken(id: string, accessToken: string): Promise<void> {
  return apiFetch<void>(`/api/simulations/${encodeURIComponent(id)}/share`, {
    method: 'DELETE',
    accessToken,
    expectNoContent: true,
  })
}

export function getSharedSimulation(token: string): Promise<{
  id: string
  created_at: string
  name?: string | null
  result: OptimizedResult
}> {
  return apiFetch(`/api/share/${encodeURIComponent(token)}`)
}

// --- Simulation stats (E4) ---

export interface SimulationStats {
  total_count: number
  avg_monthly_installment: string | null
  avg_loan_duration_months: number | null
  total_principal: string | null
  avg_down_payment: string | null
}

export function getSimulationStats(accessToken: string): Promise<SimulationStats> {
  return apiFetch<SimulationStats>('/api/simulations/stats', { accessToken })
}

// --- User preferences (E1) ---

export interface UserPreferences {
  default_country: string
  default_optimization_preference: string
  currency_display: 'symbol' | 'code'
}

export function getPreferences(accessToken: string): Promise<UserPreferences> {
  return apiFetch<UserPreferences>('/api/preferences', { accessToken })
}

export function updatePreferences(
  prefs: Partial<UserPreferences>,
  accessToken: string,
): Promise<UserPreferences> {
  return apiFetch<UserPreferences>('/api/preferences', {
    method: 'PUT',
    body: prefs,
    accessToken,
  })
}

// --- Country profiles (C1) ---

export interface LtvRateTier {
  ltv_max: string
  rate_delta: string
}

export interface CountryProfile {
  code: string
  currency: string
  annual_rate_average: string
  annual_rate_best: string
  insurance_rate_average: string
  insurance_rate_best: string
  purchase_tax_rate: string
  taxes_financeable: boolean
  min_down_payment_ratio: string
  max_debt_ratio: string
  max_loan_duration_months: number
  last_updated_date: string
  has_live_source: boolean
  ltv_rate_tiers: LtvRateTier[]
}

export interface ProfilesResponse {
  profiles: Record<string, CountryProfile>
}

export function listProfiles(): Promise<ProfilesResponse> {
  return apiFetch<ProfilesResponse>('/api/profiles')
}

export function getProfile(country: string): Promise<CountryProfile> {
  return apiFetch<CountryProfile>(`/api/profiles/${encodeURIComponent(country)}`)
}

export function refreshRate(
  country: string,
): Promise<{ country: string; annual_rate_average: string }> {
  return apiFetch(`/api/profiles/${encodeURIComponent(country)}/refresh`, {
    method: 'POST',
    timeoutMs: RATE_REFRESH_TIMEOUT_MS,
  })
}

// --- Rate alerts (C5) ---

export interface RateAlert {
  id: string
  country: string
  target_rate: string
  active: boolean
  created_at: string
  last_notified_at: string | null
}

export function listAlerts(accessToken: string): Promise<{ alerts: RateAlert[] }> {
  return apiFetch<{ alerts: RateAlert[] }>('/api/alerts', { accessToken })
}

export function createAlert(
  country: string,
  target_rate: string,
  accessToken: string,
): Promise<RateAlert> {
  return apiFetch<RateAlert>('/api/alerts', {
    method: 'POST',
    body: { country, target_rate },
    accessToken,
  })
}

export function deleteAlert(id: string, accessToken: string): Promise<void> {
  return apiFetch<void>(`/api/alerts/${encodeURIComponent(id)}`, {
    method: 'DELETE',
    accessToken,
    expectNoContent: true,
  })
}

// --- API keys (E3) ---

export interface ApiKey {
  id: string
  name: string
  key_prefix: string
  created_at: string
  last_used_at: string | null
}

export interface CreatedApiKey extends ApiKey {
  key: string
}

export function listApiKeys(accessToken: string): Promise<ApiKey[]> {
  return apiFetch<ApiKey[]>('/api/keys', { accessToken })
}

export function createApiKey(name: string, accessToken: string): Promise<CreatedApiKey> {
  return apiFetch<CreatedApiKey>('/api/keys', {
    method: 'POST',
    body: { name },
    accessToken,
  })
}

export function deleteApiKey(id: string, accessToken: string): Promise<void> {
  return apiFetch<void>(`/api/keys/${encodeURIComponent(id)}`, {
    method: 'DELETE',
    accessToken,
    expectNoContent: true,
  })
}
