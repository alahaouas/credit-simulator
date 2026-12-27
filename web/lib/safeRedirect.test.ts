import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { safeRedirectPath } from './safeRedirect.ts'

describe('safeRedirectPath', () => {
  it('accepts paths on this site', () => {
    for (const path of ['/', '/history', '/compare?ids=a,b#top']) {
      assert.equal(safeRedirectPath(path), path)
    }
  })

  it('rejects anything that could leave the site', () => {
    const rejected = [null, '', 'history', 'https://evil.example', '//evil.example', '/\\evil.example']
    for (const raw of rejected) {
      assert.equal(safeRedirectPath(raw), null)
    }
  })
})
