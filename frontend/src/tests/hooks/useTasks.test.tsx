import { renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { createElement } from 'react'
import { useTasks, useTaskCount } from '@/hooks/useTasks'
import type { TaskStatus } from '@/types/api'

function makeWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return ({ children }: { children: React.ReactNode }) =>
    createElement(QueryClientProvider, { client: qc }, children)
}

// Plain assignment instead of vi.spyOn: spyOn on fetch crashes workers on
// Node >=22.1.x (https://github.com/nodejs/node/issues/54735).
const originalFetch = globalThis.fetch
beforeEach(() => {
  globalThis.fetch = vi.fn()
})
afterEach(() => {
  globalThis.fetch = originalFetch
  vi.restoreAllMocks()
})

function ok(body: unknown): Response {
  return { ok: true, status: 200, statusText: '', json: async () => body } as Response
}

function requested(call = 0): URL {
  return new URL(String(vi.mocked(fetch).mock.calls[call][0]), 'http://localhost')
}

describe('useTasks status', () => {
  test('sends status together with paging and type when provided', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(ok([]))
    const { result } = renderHook(
      () => useTasks({ limit: 20, offset: 0, taskType: 'sync', status: 'failed' }),
      { wrapper: makeWrapper() },
    )
    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    const url = requested()
    expect(url.pathname).toBe('/api/tasks')
    expect(url.searchParams.get('status')).toBe('failed')
    expect(url.searchParams.get('task_type')).toBe('sync')
    expect(url.searchParams.get('limit')).toBe('20')
    expect(url.searchParams.get('offset')).toBe('0')
  })

  test('omits status when not provided', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(ok([]))
    const { result } = renderHook(() => useTasks({ limit: 20, offset: 0 }), { wrapper: makeWrapper() })
    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    expect(requested().searchParams.has('status')).toBe(false)
  })

  test('a different status is a different cache entry and refetches', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(ok([{ id: 1 }])).mockResolvedValueOnce(ok([{ id: 2 }]))
    let status: TaskStatus = 'failed'
    const { result, rerender } = renderHook(() => useTasks({ limit: 20, offset: 0, status }), {
      wrapper: makeWrapper(),
    })
    await waitFor(() => expect(result.current.data).toEqual([{ id: 1 }]))

    status = 'completed'
    rerender()

    await waitFor(() => expect(result.current.data).toEqual([{ id: 2 }]))
    expect(requested(1).searchParams.get('status')).toBe('completed')
  })
})

describe('useTaskCount status', () => {
  test('sends status together with task_type', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(ok({ total: 3 }))
    const { result } = renderHook(() => useTaskCount('sync', 'failed'), { wrapper: makeWrapper() })
    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    const url = requested()
    expect(url.pathname).toBe('/api/tasks/count')
    expect(url.searchParams.get('task_type')).toBe('sync')
    expect(url.searchParams.get('status')).toBe('failed')
    expect(result.current.data).toEqual({ total: 3 })
  })

  test('sends only status when there is no type', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(ok({ total: 1 }))
    const { result } = renderHook(() => useTaskCount(undefined, 'failed'), { wrapper: makeWrapper() })
    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    expect(requested().searchParams.get('status')).toBe('failed')
    expect(requested().searchParams.has('task_type')).toBe(false)
  })

  test('without arguments the request has no query string', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(ok({ total: 0 }))
    const { result } = renderHook(() => useTaskCount(), { wrapper: makeWrapper() })
    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    expect(String(vi.mocked(fetch).mock.calls[0][0])).toBe('/api/tasks/count')
  })
})
