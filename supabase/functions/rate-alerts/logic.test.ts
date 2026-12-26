import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  formatMicrosAsPercent,
  isWithinCooldown,
  parseBoeCsvLatest,
  parseFractionToMicros,
  parsePercentToMicros,
  timingSafeEqualStr,
} from './logic.ts'

describe('timingSafeEqualStr', () => {
  it('returns true for identical strings and false for any mismatch', () => {
    assert.equal(timingSafeEqualStr('secret-123', 'secret-123'), true)
    assert.equal(timingSafeEqualStr('secret-123', 'secret-124'), false)
    assert.equal(timingSafeEqualStr('secret-123', 'secret-1234'), false)
    assert.equal(timingSafeEqualStr('', 'a'), false)
    assert.equal(timingSafeEqualStr('', ''), true)
  })
})

describe('parseFractionToMicros & parsePercentToMicros', () => {
  it('parses decimal fractions and percentages into identical micro-units', () => {
    assert.equal(parseFractionToMicros('0.035'), 35_000)
    assert.equal(parsePercentToMicros('3.5'), 35_000)
    assert.equal(parseFractionToMicros('0.029'), parsePercentToMicros('2.9'))
    assert.equal(parseFractionToMicros('0.0345'), 34_500)
    assert.equal(parsePercentToMicros('3.45'), 34_500)
  })

  it('rejects malformed, negative, or scientific-notation strings', () => {
    assert.equal(parseFractionToMicros(''), null)
    assert.equal(parseFractionToMicros('-0.03'), null)
    assert.equal(parseFractionToMicros('1E-7'), null)
    assert.equal(parsePercentToMicros('.'), null)
    assert.equal(parsePercentToMicros('abc'), null)
  })
})

describe('formatMicrosAsPercent', () => {
  it('formats micro-units to 2 decimal places', () => {
    assert.equal(formatMicrosAsPercent(35_200), '3.52')
    assert.equal(formatMicrosAsPercent(30_000), '3.00')
  })
})

describe('isWithinCooldown', () => {
  const now = Date.parse('2026-12-26T12:00:00Z')

  it('returns false when never notified or timestamp is invalid', () => {
    assert.equal(isWithinCooldown(null, now, 7), false)
    assert.equal(isWithinCooldown(undefined, now, 7), false)
    assert.equal(isWithinCooldown('not-a-date', now, 7), false)
  })

  it('returns true inside cooldown window and respects 1-hour cron slack', () => {
    assert.equal(isWithinCooldown('2026-12-25T12:00:00Z', now, 7), true)
    assert.equal(isWithinCooldown('2026-12-19T13:00:01Z', now, 7), true)
    // 6d 23h elapsed (within the 1-hour tolerance) -> cooldown elapsed, ready to notify
    assert.equal(isWithinCooldown('2026-12-19T13:00:00Z', now, 7), false)
    assert.equal(isWithinCooldown('2026-12-01T00:00:00Z', now, 7), false)
  })
})

describe('parseBoeCsvLatest', () => {
  it('returns the latest non-empty IUMTLMV row in micro-units', () => {
    const csv = [
      'DATE,IUMTLMV,OTHER',
      '31 Jan 2026,4.82,1',
      '28 Feb 2026,4.65,2',
      '31 Mar 2026,,3',
    ].join('\n')
    assert.equal(parseBoeCsvLatest(csv), 46_500)
  })

  it('throws when IUMTLMV column is missing or response has no data rows', () => {
    assert.throws(() => parseBoeCsvLatest('DATE,OTHER\n31 Jan 2026,1'), /IUMTLMV column not found/)
    assert.throws(() => parseBoeCsvLatest('DATE,IUMTLMV'), /No BoE data returned/)
  })
})
