import { describe, test, expect } from 'vitest'
import { FALLBACK_STATUS_COLOUR, statusColour } from '@/utils/statusColours'

describe('statusColour', () => {
  test('pipeline statuses that echo a brand accent use that accent, like their badges', () => {
    expect(statusColour('routed')).toBe('var(--color-ocean-500)')
    expect(statusColour('matched')).toBe('var(--color-seafoam-500)')
    expect(statusColour('error')).toBe('var(--color-ember-500)')
  })

  test.each([
    'pending',
    'discovered',
    'downloading',
    'downloaded',
    'unmatched',
    'matched',
    'routing',
    'routed',
    'error',
  ])('%s has its own color', (status) => {
    expect(statusColour(status)).not.toBe(FALLBACK_STATUS_COLOUR)
  })

  test('every status gets a distinct color so slices can be told apart', () => {
    const statuses = ['pending', 'discovered', 'downloading', 'downloaded', 'unmatched', 'matched', 'routing', 'routed', 'error']
    expect(new Set(statuses.map(statusColour)).size).toBe(statuses.length)
  })

  test('an unknown status falls back to a neutral color', () => {
    expect(statusColour('something-new')).toBe(FALLBACK_STATUS_COLOUR)
  })
})
