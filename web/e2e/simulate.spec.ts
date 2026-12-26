import { test, expect, type Page } from '@playwright/test'
import { injectSession, mockSupabaseAuth, MOCK_SIMULATE_RESPONSE as MOCK_RESPONSE } from './fixtures'

// Pin the UI locale and mark the onboarding tour as done so it doesn't
// auto-start and interfere with form interactions.
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem('locale', 'en')
    window.localStorage.setItem('credit_simulator_tour_done', '1')
  })
})

test('simulator happy path: form → results page', async ({ page }) => {
  await page.route(/\/api\/simulate/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(MOCK_RESPONSE),
    })
  })

  await page.goto('/simulate')

  await page.locator('#property_price').fill('300000')
  await page.locator('#monthly_net_income').fill('4000')
  await page.locator('#available_savings').fill('80000')

  await page.locator('form button[type=submit]').click()

  await page.waitForURL(/\/results$/)
  await expect(page.locator('h1')).toBeVisible()

  // Monthly installment shown formatted as en-US
  await expect(page.getByText('€1,407.70')).toBeVisible()
})

test('simulator surfaces backend validation error', async ({ page }) => {
  await page.route(/\/api\/simulate/, async (route) => {
    await route.fulfill({
      status: 422,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Insufficient savings for any feasible plan' }),
    })
  })

  await page.goto('/simulate')
  await page.locator('#property_price').fill('500000')
  await page.locator('#monthly_net_income').fill('1000')
  await page.locator('#available_savings').fill('1000')
  await page.locator('form button[type=submit]').click()

  await expect(page.getByText(/insufficient savings/i)).toBeVisible()
  await expect(page).toHaveURL(/\/simulate$/)
})

// Tweaked response: lower rate → lower monthly installment and total cost
const MOCK_TWEAKED_RESPONSE = {
  result: {
    ...MOCK_RESPONSE.result,
    plan: {
      ...MOCK_RESPONSE.result.plan,
      annual_interest_rate: '0.0300',
      monthly_emi: '1270.00',
      monthly_installment: '1337.20',
      total_interest_paid: '112600.00',
      total_cost_of_credit: '132760.00',
    },
  },
  sweet_spot: null,
  schedule: null,
}

async function goToResults(page: Page) {
  let callCount = 0
  await page.route(/\/api\/simulate/, async (route) => {
    callCount++
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(callCount === 1 ? MOCK_RESPONSE : MOCK_TWEAKED_RESPONSE),
    })
  })
  await page.goto('/simulate')
  await page.locator('#property_price').fill('300000')
  await page.locator('#monthly_net_income').fill('4000')
  await page.locator('#available_savings').fill('80000')
  await page.locator('form button[type=submit]').click()
  await page.waitForURL(/\/results$/)
}

test('what-if panel is visible on results page with original values', async ({ page }) => {
  await page.route(/\/api\/simulate/, async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(MOCK_RESPONSE) })
  })
  await page.goto('/simulate')
  await page.locator('#property_price').fill('300000')
  await page.locator('#monthly_net_income').fill('4000')
  await page.locator('#available_savings').fill('80000')
  await page.locator('form button[type=submit]').click()
  await page.waitForURL(/\/results$/)

  await expect(page.getByText('What-if tweaking')).toBeVisible()
  await expect(page.locator('#whatif-rate')).toHaveValue('3.45')
  await expect(page.locator('#whatif-duration')).toHaveValue('300')
  // Delta table should not yet be shown (no changes made)
  await expect(page.getByText('Original')).not.toBeVisible()
})

test('what-if panel shows delta table after rate change', async ({ page }) => {
  await goToResults(page)

  await expect(page.getByText('What-if tweaking')).toBeVisible()

  // Change rate to trigger re-simulation
  await page.locator('#whatif-rate').fill('3.00')

  // Delta table should appear after debounce + API response
  await expect(page.getByText('Original')).toBeVisible({ timeout: 3000 })
  await expect(page.getByText('Tweaked')).toBeVisible()
  await expect(page.getByText('Delta')).toBeVisible()

  // Monthly installment delta cell should show a negative (green) delta
  const deltaCell = page.locator('[data-testid="whatif-delta-Monthly installment"]')
  await expect(deltaCell).toBeVisible()
  await expect(deltaCell).toHaveClass(/text-green/)
})

test('what-if reset restores original values and hides delta table', async ({ page }) => {
  await goToResults(page)

  await page.locator('#whatif-rate').fill('3.00')
  await expect(page.getByText('Original')).toBeVisible({ timeout: 3000 })

  await page.getByText('Reset').click()

  await expect(page.locator('#whatif-rate')).toHaveValue('3.45')
  await expect(page.getByText('Original')).not.toBeVisible()
})

// ---------------------------------------------------------------------------
// History: the API saves a simulation only when the request carries a token
// ---------------------------------------------------------------------------

test.describe('simulation request authentication', () => {
  function recordAuthHeaders(page: Page) {
    const headers: (string | undefined)[] = []
    page.on('request', (req) => {
      if (/\/api\/simulate$/.test(req.url())) headers.push(req.headers()['authorization'])
    })
    return headers
  }

  test('signed in: the form sends the token, what-if tweaks do not', async ({ page }) => {
    await injectSession(page)
    await mockSupabaseAuth(page)
    const headers = recordAuthHeaders(page)

    await goToResults(page)
    expect(headers).toEqual(['Bearer fake-access-token'])

    await page.locator('#whatif-rate').fill('3.00')
    await expect(page.getByText('Original')).toBeVisible({ timeout: 3000 })
    expect(headers).toEqual(['Bearer fake-access-token', undefined])
  })

  test('signed out: the form sends no token', async ({ page }) => {
    const headers = recordAuthHeaders(page)
    await goToResults(page)
    expect(headers).toEqual([undefined])
  })
})

// ---------------------------------------------------------------------------
// A2: Clone pre-fill (SESSION_CLONE_KEY → SimulatorForm hydration)
// ---------------------------------------------------------------------------

test('simulator form pre-fills from SESSION_CLONE_KEY (A2)', async ({ page }) => {
  // Land on any page to get a sessionStorage context, then write the clone key
  await page.goto('/')
  await page.evaluate(() => {
    window.sessionStorage.setItem('simulator_clone', JSON.stringify({
      property_price: '450000',
      monthly_net_income: '5500',
      available_savings: '100000',
      optimization_preference: 'minimize_total_cost',
    }))
  })

  // Navigate to /simulate — useEffect fires on mount, reads and removes the key
  await page.goto('/simulate')

  await expect(page.locator('#property_price')).toHaveValue('450000')
  await expect(page.locator('#monthly_net_income')).toHaveValue('5500')
  await expect(page.locator('#available_savings')).toHaveValue('100000')
})

test('SESSION_CLONE_KEY is removed after form hydration (A2)', async ({ page }) => {
  await page.goto('/')
  await page.evaluate(() => {
    window.sessionStorage.setItem('simulator_clone', JSON.stringify({
      property_price: '450000',
      monthly_net_income: '5500',
      available_savings: '100000',
    }))
  })

  await page.goto('/simulate')

  // Wait for the form to be hydrated with the clone data before checking sessionStorage
  await expect(page.locator('#property_price')).toHaveValue('450000')

  // After hydration the key must be gone so a subsequent reload starts fresh
  const remaining = await page.evaluate(() => window.sessionStorage.getItem('simulator_clone'))
  expect(remaining).toBeNull()
})

// ---------------------------------------------------------------------------
// C4 — custom profile overrides
// ---------------------------------------------------------------------------

test('C4: custom profile overrides are included in the simulate request body', async ({ page }) => {
  let capturedBody: Record<string, unknown> | null = null

  await page.route(/\/api\/profiles\/BE/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        code: 'BE',
        currency: '€',
        annual_rate_average: '0.0345',
        annual_rate_best: '0.0310',
        insurance_rate_average: '0.0030',
        insurance_rate_best: '0.0020',
        purchase_tax_rate: '0.12',
        taxes_financeable: false,
        min_down_payment_ratio: '0.10',
        max_debt_ratio: '0.33',
        max_loan_duration_months: 360,
        last_updated_date: '2026-05-01',
        ltv_rate_tiers: [],
      }),
    })
  })

  await page.route(/\/api\/simulate/, async (route) => {
    capturedBody = await route.request().postDataJSON()
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(MOCK_RESPONSE),
    })
  })

  await page.goto('/simulate')

  // Select Belgium to reveal the custom profile section
  await page.locator('#country').selectOption('BE')

  // Open the details panel first — inputs inside a closed <details> are hidden
  // by the browser regardless of DOM presence
  await page.locator('details summary', { hasText: 'Customize profile' }).click()

  // Wait for profile loading to finish (spinner gone, inputs rendered)
  await expect(page.locator('#custom-profile-overrides input[type="number"]').first()).toBeVisible({ timeout: 5000 })

  // Override the annual interest rate to 5 %
  await page.locator('#custom-profile-overrides input[type="number"]').first().fill('5')

  // Fill mandatory form fields and submit
  await page.locator('#property_price').fill('300000')
  await page.locator('#monthly_net_income').fill('4000')
  await page.locator('#available_savings').fill('80000')
  await page.locator('form button[type=submit]').click()

  await page.waitForURL(/\/results$/)

  // pctToFraction('5') → '0.05'
  expect(capturedBody).not.toBeNull()
  expect((capturedBody as Record<string, unknown>).annual_interest_rate).toBe('0.05')
  expect((capturedBody as Record<string, unknown>).country).toBe('BE')
})

test('C3: refreshed live rate is sent on submit even when custom profile stays collapsed', async ({ page }) => {
  let capturedBody: Record<string, unknown> | null = null

  await page.route(/\/api\/profiles\/FR$/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        code: 'FR',
        currency: 'EUR',
        annual_rate_average: '0.0350',
        annual_rate_best: '0.0290',
        insurance_rate_average: '0.0030',
        insurance_rate_best: '0.0010',
        purchase_tax_rate: '0.075',
        taxes_financeable: false,
        min_down_payment_ratio: '0.00',
        max_debt_ratio: '0.35',
        max_loan_duration_months: 300,
        last_updated_date: '',
        ltv_rate_tiers: [],
      }),
    })
  })

  await page.route(/\/api\/profiles\/FR\/refresh$/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ country: 'FR', annual_rate_average: '0.0315' }),
    })
  })

  await page.route(/\/api\/simulate/, async (route) => {
    capturedBody = await route.request().postDataJSON()
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(MOCK_RESPONSE),
    })
  })

  await page.goto('/simulate')
  await page.locator('#country').selectOption('FR')
  await page.getByRole('button', { name: /refresh live rate/i }).click()
  await expect(page.getByText(/Live: 3\.1500%/i)).toBeVisible()

  await page.locator('#property_price').fill('300000')
  await page.locator('#monthly_net_income').fill('4000')
  await page.locator('#available_savings').fill('80000')
  await page.locator('form button[type=submit]').click()
  await page.waitForURL(/\/results$/)

  expect(capturedBody).not.toBeNull()
  expect((capturedBody as Record<string, unknown> | null)?.annual_interest_rate).toBe('0.0315')
})

test('C4: best profile quality prefills overrides from annual_rate_best', async ({ page }) => {
  await page.route(/\/api\/profiles\/FR$/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        code: 'FR',
        currency: 'EUR',
        annual_rate_average: '0.0350',
        annual_rate_best: '0.0290',
        insurance_rate_average: '0.0030',
        insurance_rate_best: '0.0010',
        purchase_tax_rate: '0.075',
        taxes_financeable: false,
        min_down_payment_ratio: '0.00',
        max_debt_ratio: '0.35',
        max_loan_duration_months: 300,
        last_updated_date: '',
        ltv_rate_tiers: [],
      }),
    })
  })

  await page.goto('/simulate')
  await page.locator('#country').selectOption('FR')
  await page.locator('#profile_quality').selectOption('best')
  await page.locator('details summary', { hasText: 'Customize profile' }).click()

  await expect(page.locator('#custom-profile-overrides input[type="number"]').first()).toHaveValue('2.9000')
  // The live rate is a market average: it must not replace the 'best' rate.
  await expect(page.getByRole('button', { name: /refresh live rate/i })).toHaveCount(0)
})

test('C3: a live rate that arrives after switching country is not applied', async ({ page }) => {
  let capturedBody: Record<string, unknown> | null = null
  let releaseRefresh = () => {}
  const refreshHeld = new Promise<void>((resolve) => { releaseRefresh = resolve })

  await page.route(/\/api\/profiles\/(FR|DE)$/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        code: route.request().url().slice(-2),
        currency: 'EUR',
        annual_rate_average: '0.0350',
        annual_rate_best: '0.0290',
        insurance_rate_average: '0.0030',
        insurance_rate_best: '0.0010',
        purchase_tax_rate: '0.05',
        taxes_financeable: false,
        min_down_payment_ratio: '0.00',
        max_debt_ratio: '0.35',
        max_loan_duration_months: 300,
        last_updated_date: '',
        ltv_rate_tiers: [],
      }),
    })
  })
  await page.route(/\/api\/profiles\/FR\/refresh$/, async (route) => {
    await refreshHeld
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ country: 'FR', annual_rate_average: '0.0999' }),
    })
  })
  await page.route(/\/api\/simulate/, async (route) => {
    capturedBody = await route.request().postDataJSON()
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(MOCK_RESPONSE) })
  })

  await page.goto('/simulate')
  await page.locator('#country').selectOption('FR')
  await page.getByRole('button', { name: /refresh live rate/i }).click()
  await page.locator('#country').selectOption('DE')
  const refreshed = page.waitForResponse(/\/api\/profiles\/FR\/refresh$/)
  releaseRefresh()
  await refreshed
  await expect(page.getByRole('button', { name: /refresh live rate/i })).toBeEnabled()
  await expect(page.getByText(/Live: /)).toHaveCount(0)

  await page.locator('#property_price').fill('300000')
  await page.locator('#monthly_net_income').fill('4000')
  await page.locator('#available_savings').fill('80000')
  await page.locator('form button[type=submit]').click()
  await page.waitForURL(/\/results$/)
  expect((capturedBody as Record<string, unknown> | null)?.country).toBe('DE')
  expect((capturedBody as Record<string, unknown> | null)?.annual_interest_rate).toBeUndefined()
})

test('results sweet-spot table renders real backend shape with ISO currency and no NaN', async ({ page }) => {
  const sweetSpotResponse = {
    result: {
      ...MOCK_RESPONSE.result,
      currency: 'EUR',
      country: 'FR',
      purchase_taxes: '22500.00',
    },
    sweet_spot: {
      milestones: [
        {
          label: 'Minimum down payment',
          down_payment: '22500.00',
          loan_principal: '300000.00',
          plan: {
            ...MOCK_RESPONSE.result.plan,
            monthly_installment: '1500.00',
            total_cost_of_credit: '160000.00',
          },
          ltv_ratio: '1.0000',
          dti_ratio: '0.3750',
          savings_remaining: '57500.00',
          is_sweet_spot: false,
          effective_rate: '0.0375',
          is_rate_floor: false,
          is_user_choice: false,
        },
        {
          label: 'Sweet spot',
          down_payment: '60000.00',
          loan_principal: '262500.00',
          plan: {
            ...MOCK_RESPONSE.result.plan,
            monthly_installment: '1320.00',
            total_cost_of_credit: '135000.00',
          },
          ltv_ratio: '0.8750',
          dti_ratio: '0.3300',
          savings_remaining: '20000.00',
          is_sweet_spot: true,
          effective_rate: '0.0340',
          is_rate_floor: true,
          is_user_choice: false,
        },
      ],
      sweet_spot_reason: 'Maximise down payment up to reserve floor.',
      reserve_warning: '',
      duration_months: 300,
      marginal_saving_per_1k: '520.00',
      effective_annual_yield: '0.0365',
      opportunity_cost_rate: '0.0300',
      down_payment_is_efficient: true,
      rate_floor_down_payment: '60000.00',
      tier_economics: [],
      crossover_note: '',
    },
    schedule: null,
  }

  await page.route(/\/api\/simulate/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(sweetSpotResponse),
    })
  })

  await page.goto('/simulate')
  await page.locator('#property_price').fill('300000')
  await page.locator('#monthly_net_income').fill('4000')
  await page.locator('#available_savings').fill('80000')
  await page.locator('form button[type=submit]').click()
  await page.waitForURL(/\/results$/)

  // ISO currency 'EUR' renders as '€' (never 'EUR1,407.70')
  await expect(page.getByText('€1,407.70')).toBeVisible()
  await expect(page.getByText('EUR1,407.70')).toHaveCount(0)

  // Sweet-spot table shows valid values with no NaN
  const table = page.locator('table').first()
  await expect(table).toContainText('€1,500.00')
  await expect(table).toContainText('€1,320.00')
  await expect(table).toContainText('€25,000.00')
  await expect(table).toContainText('3.75%')
  await expect(table).toContainText('3.40%')
  await expect(table).not.toContainText('NaN')

  // France purchase-tax breakdown matches 7.50% (€22,500.00 on €300k)
  await expect(page.getByText('7.50%')).toBeVisible()
  await expect(page.getByText('€22,500.00').first()).toBeVisible()

  // Computed plan insights (APR, LTV, DTI) and sweet-spot summary cards & badges
  await expect(page.getByText('Effective APR')).toBeVisible()
  await expect(page.getByText('3.87%')).toBeVisible()
  await expect(page.getByText('LTV ratio')).toBeVisible()
  await expect(page.getByText('89.6%')).toBeVisible()
  await expect(page.getByText('Debt-to-income (DTI)')).toBeVisible()
  await expect(page.getByText('Marginal saving / 1k')).toBeVisible()
  await expect(page.getByText('€520.00')).toBeVisible()
  await expect(page.getByText('Rate floor')).toBeVisible()
})

test('saved preferences hydrate /simulate and control currency code display on /results', async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem(
      'credit_simulator_prefs',
      JSON.stringify({
        default_country: 'FR',
        default_optimization_preference: 'minimize_total_cost',
        currency_display: 'code',
      }),
    )
  })
  await page.route(/\/api\/profiles\/FR$/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        code: 'FR',
        currency: 'EUR',
        annual_rate_average: '0.0350',
        annual_rate_best: '0.0290',
        insurance_rate_average: '0.0030',
        insurance_rate_best: '0.0010',
        purchase_tax_rate: '0.075',
        taxes_financeable: false,
        min_down_payment_ratio: '0.00',
        max_debt_ratio: '0.35',
        max_loan_duration_months: 300,
        last_updated_date: '',
        ltv_rate_tiers: [],
      }),
    })
  })
  await page.route(/\/api\/simulate/, async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ...MOCK_RESPONSE,
        result: { ...MOCK_RESPONSE.result, currency: 'EUR' },
      }),
    })
  })

  await page.goto('/simulate')
  await expect(page.locator('#country')).toHaveValue('FR')
  await expect(page.locator('#optimization_preference')).toHaveValue('minimize_total_cost')

  await page.locator('#property_price').fill('300000')
  await page.locator('#monthly_net_income').fill('4000')
  await page.locator('#available_savings').fill('80000')
  await page.locator('form button[type=submit]').click()
  await page.waitForURL(/\/results$/)

  await expect(page.getByText('EUR 1,407.70')).toBeVisible()
  // Every panel follows the preference, not only the cards at the top.
  await expect(page.getByLabel(/down payment \(EUR\)/i)).toBeVisible()
  await expect(page.locator('main')).not.toContainText('€')
})

test('a saved preference does not undo a choice made while it was loading', async ({ page }) => {
  await injectSession(page)
  await mockSupabaseAuth(page)
  let release = () => {}
  const held = new Promise<void>((resolve) => { release = resolve })
  await page.route(/\/api\/preferences$/, async (route) => {
    await held
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        default_country: 'FR',
        default_optimization_preference: 'minimize_total_cost',
        currency_display: 'symbol',
      }),
    })
  })
  await page.route(/\/api\/profiles\//, (route) => route.fulfill({ status: 404, body: '{}' }))

  await page.goto('/simulate')
  await page.locator('#country').selectOption('DE')
  const loaded = page.waitForResponse(/\/api\/preferences$/)
  release()
  await loaded
  // The untouched field follows the preference; the chosen country stays.
  await expect(page.locator('#optimization_preference')).toHaveValue('minimize_total_cost')
  await expect(page.locator('#country')).toHaveValue('DE')
})

test('advanced constraints in SimulatorForm are sent in simulate request', async ({ page }) => {
  let capturedBody: Record<string, unknown> | null = null
  await page.route(/\/api\/simulate/, async (route) => {
    capturedBody = await route.request().postDataJSON()
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(MOCK_RESPONSE),
    })
  })

  await page.goto('/simulate')
  await page.locator('#property_price').fill('300000')
  await page.locator('#monthly_net_income').fill('4000')
  await page.locator('#available_savings').fill('80000')

  await page.getByText('Advanced constraints & options').click()
  await page.locator('#purchase_taxes').fill('20000')
  await page.locator('#fixed_loan_duration_months').fill('240')
  await page.locator('#max_monthly_payment').fill('1500')
  await page.locator('#preferred_down_payment').fill('50000')
  await page.locator('#opportunity_cost_rate_pct').fill('4')

  await page.locator('form button[type=submit]').click()
  await page.waitForURL(/\/results$/)

  const body = capturedBody as Record<string, unknown> | null
  expect(body?.purchase_taxes).toBe('20000')
  expect(body?.fixed_loan_duration_months).toBe(240)
  expect(body?.max_monthly_payment).toBe('1500')
  expect(body?.preferred_down_payment).toBe('50000')
  expect(body?.opportunity_cost_rate).toBe('0.04')
})
