import { renderHook, act } from '@testing-library/react'
import { MemoryRouter, useNavigate } from 'react-router'
import { describe, test, expect } from 'vitest'
import { createElement } from 'react'
import { useInitialUrlChoice } from '@/hooks/useInitialUrlChoice'

const ALLOWED = ['unmatched', 'error', 'routed'] as const

function renderAt(url: string) {
  return renderHook(
    () => ({ choice: useInitialUrlChoice('status', ALLOWED), navigate: useNavigate() }),
    {
      wrapper: ({ children }: { children: React.ReactNode }) =>
        createElement(MemoryRouter, { initialEntries: [url] }, children),
    },
  )
}

describe('useInitialUrlChoice', () => {
  test('returns the value when it is allowed', () => {
    expect(renderAt('/files?status=unmatched').result.current.choice).toBe('unmatched')
  })

  test('returns null when the parameter is absent', () => {
    expect(renderAt('/files').result.current.choice).toBeNull()
  })

  test('returns null when the value is not in the allowed list', () => {
    expect(renderAt('/files?status=bogus').result.current.choice).toBeNull()
  })

  test('returns null for a case variant', () => {
    expect(renderAt('/files?status=Unmatched').result.current.choice).toBeNull()
  })

  test('ignores other parameters', () => {
    expect(renderAt('/files?foo=bar&status=error').result.current.choice).toBe('error')
  })

  test('uses the first value when the parameter repeats', () => {
    expect(renderAt('/files?status=error&status=unmatched').result.current.choice).toBe('error')
  })

  test('is read once: a later URL change does not change it', () => {
    const { result } = renderAt('/files?status=unmatched')
    act(() => result.current.navigate('/files?status=error'))
    expect(result.current.choice).toBe('unmatched')
  })
})
