import { describe, test, expect } from 'vitest'
import { formatDuration } from '@/utils/formatDuration'

describe('formatDuration', () => {
  test.each([
    [604800, '7 days'],
    [86400, '1 day'],
    [172800, '2 days'],
    [3600, '1 hour'],
    [7200, '2 hours'],
    [176400, '49 hours'],
    [60, '1 minute'],
    [300, '5 minutes'],
    [90, '90 seconds'],
    [5, '5 seconds'],
    [1, '1 second'],
    [0, '0 seconds'],
  ])('%i seconds -> %s', (seconds, expected) => {
    expect(formatDuration(seconds)).toBe(expected)
  })

  test.each([[-1], [Number.NaN], [Number.POSITIVE_INFINITY], [1.5]])('leaves %s as plain seconds', (seconds) => {
    expect(formatDuration(seconds)).toBe(`${seconds}s`)
  })
})
