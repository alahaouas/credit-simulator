import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'
import {
  ApiError,
  deleteSimulation,
  getSharedSimulation,
  listSimulations,
  simulate,
} from './api.ts'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
})

describe('web/lib/api apiFetch helper', () => {
  it('URL-encodes path parameters such as share tokens', async () => {
    let capturedUrl = ''
    globalThis.fetch = (async (input: string | URL | Request) => {
      capturedUrl = String(input)
      return new Response(JSON.stringify({ id: '1', created_at: '2026-01-01', result: {} }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    }) as typeof fetch

    await getSharedSimulation('../admin?x=1')
    assert.equal(capturedUrl, '/api/share/..%2Fadmin%3Fx%3D1')
  })

  it('sends Authorization header and JSON Content-Type for POST with token', async () => {
    let capturedHeaders: Record<string, string> = {}
    let capturedMethod = ''
    globalThis.fetch = (async (_input: string | URL | Request, init?: RequestInit) => {
      capturedMethod = init?.method ?? ''
      capturedHeaders = (init?.headers as Record<string, string>) ?? {}
      return new Response(JSON.stringify({ result: {}, sweet_spot: null, schedule: null }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    }) as typeof fetch

    await simulate(
      { property_price: '300000', monthly_net_income: '4000', available_savings: '80000' },
      'tok-xyz',
    )
    assert.equal(capturedMethod, 'POST')
    assert.equal(capturedHeaders['Content-Type'], 'application/json')
    assert.equal(capturedHeaders['Authorization'], 'Bearer tok-xyz')
  })

  it('throws ApiError with backend detail message on non-2xx responses', async () => {
    globalThis.fetch = (async () =>
      new Response(JSON.stringify({ detail: 'Infeasible savings' }), {
        status: 422,
        statusText: 'Unprocessable Entity',
        headers: { 'Content-Type': 'application/json' },
      })) as typeof fetch

    await assert.rejects(
      () => listSimulations('tok-xyz'),
      (err: unknown) =>
        err instanceof ApiError && err.status === 422 && err.message === 'Infeasible savings',
    )
  })

  it('handles 204 No Content cleanly on DELETE', async () => {
    globalThis.fetch = (async () => new Response(null, { status: 204 })) as typeof fetch
    const res = await deleteSimulation('sim-123', 'tok-xyz')
    assert.equal(res, undefined)
  })
})
