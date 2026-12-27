import { test, expect } from '@playwright/test'
import { mockSignedIn, mockSignedOut } from './fixtures'

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => window.localStorage.setItem('locale', 'en'))
})

test('alerts page prompts sign-in when not authenticated (C5)', async ({ page }) => {
  await mockSignedOut(page)
  await page.goto('/alerts')
  await expect(page.getByText('Sign in to manage rate alerts.')).toBeVisible()
})

test('alerts page renders the create form for a signed-in user', async ({ page }) => {
  await mockSignedIn(page)
  await page.route('**/api/alerts', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ alerts: [] }),
    })
  })

  await page.goto('/alerts')

  await expect(page.getByRole('heading', { name: 'Rate alerts' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Add alert' })).toBeVisible()
  await expect(page.getByText('No rate alerts set.')).toBeVisible()
})

test('alerts page lists existing alerts', async ({ page }) => {
  await mockSignedIn(page)
  await page.route('**/api/alerts', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        alerts: [
          {
            id: 'a1',
            country: 'FR',
            target_rate: '0.0300',
            active: true,
            created_at: '2026-05-17T09:00:00+00:00',
            last_notified_at: null,
          },
        ],
      }),
    })
  })

  await page.goto('/alerts')

  await expect(page.getByText('FR — 3.00%')).toBeVisible()
  // Default selected country is a live-source country (FR), while BE is disabled
  await expect(page.locator('#country')).toHaveValue('FR')
  await expect(page.locator('#country option[value="BE"]')).toBeDisabled()
})

test('alerts page surfaces load errors instead of failing silently', async ({ page }) => {
  await mockSignedIn(page)
  await page.route('**/api/alerts', async (route) => {
    await route.fulfill({
      status: 500,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Database unavailable' }),
    })
  })

  await page.goto('/alerts')

  await expect(page.getByRole('main').getByRole('alert')).toContainText('Database unavailable')
})

test('alerts page: a session that expired in the meantime brings back the sign-in prompt', async ({ page }) => {
  await mockSignedIn(page)
  await page.route('**/api/alerts', (route) => route.fulfill({ json: { alerts: [] } }))
  await page.goto('/alerts')
  await expect(page.getByText('No rate alerts set.')).toBeVisible()

  await mockSignedOut(page)
  // Coming back to the tab drops the token kept in memory.
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
  await page.locator('#targetRate').fill('3')
  await page.getByRole('button', { name: 'Add alert' }).click()
  await expect(page.getByText('Sign in to manage rate alerts.')).toBeVisible()
})
