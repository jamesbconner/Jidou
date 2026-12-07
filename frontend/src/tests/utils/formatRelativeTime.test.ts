import { describe, test, expect } from 'vitest'
import { formatRelativeTime } from '@/utils/formatRelativeTime'

const NOW = Date.parse('2026-12-06T12:00:00Z')
const ago = (ms: number) => new Date(NOW - ms).toISOString()
const SEC = 1000
const MIN = 60 * SEC
const HOUR = 60 * MIN
const DAY = 24 * HOUR

describe('formatRelativeTime', () => {
  test.each([
    ['under a minute', ago(30 * SEC), 'just now'],
    ['a future time (clock skew)', ago(-5 * MIN), 'just now'],
    ['one minute', ago(MIN), '1 min ago'],
    ['five minutes', ago(5 * MIN + 20 * SEC), '5 min ago'],
    ['three hours', ago(3 * HOUR + 10 * MIN), '3 h ago'],
    ['two days', ago(2 * DAY + 5 * HOUR), '2 d ago'],
    ['forty-five days', ago(45 * DAY), '45 d ago'],
    ['an unparseable string', 'not a date', ''],
    ['an empty string', '', ''],
  ])('%s', (_name, iso, expected) => {
    expect(formatRelativeTime(iso, NOW)).toBe(expected)
  })
})
