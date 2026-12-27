import { test, expect } from '@playwright/test'

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => window.localStorage.setItem('locale', 'en'))
})

test('auth page renders the magic-link sign-in form', async ({ page }) => {
  await page.goto('/auth')
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  await expect(page.getByPlaceholder('you@example.com')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Send magic link' })).toBeVisible()
})

test('auth page: submitting an email shows the check-inbox confirmation', async ({ page }) => {
  let body: unknown
  await page.route('**/api/auth/sign-in/magic-link', async (route) => {
    body = route.request().postDataJSON()
    await route.fulfill({ json: { status: true } })
  })
  await page.goto('/auth?next=/history')

  await page.getByPlaceholder('you@example.com').fill('user@example.com')
  await page.getByRole('button', { name: 'Send magic link' }).click()

  await expect(page.getByText(/Check your inbox/i)).toBeVisible()
  expect(body).toEqual({
    email: 'user@example.com',
    callbackURL: '/history',
    errorCallbackURL: '/auth?next=%2Fhistory',
    metadata: { locale: 'en' },
  })
})

test('auth page: a next parameter to another site is ignored', async ({ page }) => {
  let callbackURL: unknown
  await page.route('**/api/auth/sign-in/magic-link', async (route) => {
    callbackURL = route.request().postDataJSON().callbackURL
    await route.fulfill({ json: { status: true } })
  })
  await page.goto('/auth?next=//evil.example')
  await page.getByPlaceholder('you@example.com').fill('user@example.com')
  await page.getByRole('button', { name: 'Send magic link' }).click()
  await expect(page.getByText(/Check your inbox/i)).toBeVisible()
  expect(callbackURL).toBe('/')
})

test('auth page: says when too many links were requested', async ({ page }) => {
  await page.route('**/api/auth/sign-in/magic-link', (route) => route.fulfill({ status: 429, json: {} }))
  await page.goto('/auth')
  await page.getByPlaceholder('you@example.com').fill('user@example.com')
  await page.getByRole('button', { name: 'Send magic link' }).click()
  await expect(page.getByText(/Too many sign-in attempts/i)).toBeVisible()
})

test('auth page: retries once and succeeds after a transient network failure', async ({ page }) => {
  let attempts = 0
  await page.route('**/api/auth/sign-in/magic-link', async (route) => {
    attempts++
    if (attempts === 1) {
      await route.abort('failed')
      return
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: '{}',
    })
  })
  await page.goto('/auth')

  await page.getByPlaceholder('you@example.com').fill('user@example.com')
  await page.getByRole('button', { name: 'Send magic link' }).click()

  await expect(page.getByText(/Check your inbox/i)).toBeVisible()
  expect(attempts).toBe(2)
})

test('auth page: shows a timeout error after both attempts fail', async ({ page }) => {
  await page.route('**/api/auth/sign-in/magic-link', async (route) => {
    await route.abort('failed')
  })
  await page.goto('/auth')

  await page.getByPlaceholder('you@example.com').fill('user@example.com')
  await page.getByRole('button', { name: 'Send magic link' }).click()

  await expect(page.getByText(/took too long/i)).toBeVisible()
})

// Better Auth sends people here when the emailed link is invalid, used or expired.
test('auth page: explains why an emailed link did not work', async ({ page }) => {
  await page.goto('/auth?error=INVALID_TOKEN')
  await expect(page.getByText(/invalid or has expired/i)).toBeVisible()
})

test('sign-in endpoints the site does not use are not reachable', async ({ request }) => {
  for (const path of ['get-session', 'jwks', 'list-sessions']) {
    expect((await request.get(`/api/auth/${path}`)).status(), path).toBe(404)
  }
  expect((await request.post('/api/auth/sign-up/email', { data: {} })).status()).toBe(404)
})

test('a signed-out visitor is told so even without a database; signing in answers 503', async ({ request }) => {
  expect((await request.get('/api/auth/token')).status()).toBe(401)
  const link = await request.post('/api/auth/sign-in/magic-link', { data: { email: 'user@example.com' } })
  expect(link.status()).toBe(503)
})

test('the uptime check reports that sign-in is not configured', async ({ request }) => {
  expect((await request.get('/api/auth/ok')).status()).toBe(503)
})
