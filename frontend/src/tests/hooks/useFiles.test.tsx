import { renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { createElement } from 'react'
import { useFiles } from '@/hooks/useFiles'

function makeWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return ({ children }: { children: React.ReactNode }) =>
    createElement(QueryClientProvider, { client: qc }, children)
}

// Duck-typed Response: the native Response crashes workers on Node >=22.1.x
// (https://github.com/nodejs/node/issues/54735). Plain assignment of fetch
// avoids the spyOn crash described in the other hook tests.
function mockResponse(body: unknown, total = 0): Response {
  return {
    ok: true,
    status: 200,
    statusText: '',
    headers: { get: (name: string) => (name.toLowerCase() === 'x-total-count' ? String(total) : null) },
    json: async () => body,
  } as unknown as Response
}

const originalFetch = globalThis.fetch

beforeEach(() => {
  globalThis.fetch = vi.fn()
})

afterEach(() => {
  globalThis.fetch = originalFetch
  vi.restoreAllMocks()
})

function requestedUrl(): string {
  return String(vi.mocked(fetch).mock.calls[0][0])
}

describe('useFiles parsedShowName', () => {
  test('sends parsed_show_name with the other filters when provided', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockResponse([], 0))
    const { result } = renderHook(
      () => useFiles({ status: 'unmatched', parsedShowName: 'Harbor Lights', limit: 200, offset: 0 }),
      { wrapper: makeWrapper() },
    )
    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    const params = new URL(requestedUrl(), 'http://localhost').searchParams
    expect(params.get('status')).toBe('unmatched')
    expect(params.get('parsed_show_name')).toBe('Harbor Lights')
    expect(params.get('limit')).toBe('200')
  })

  test('omits parsed_show_name when not provided', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockResponse([], 0))
    const { result } = renderHook(() => useFiles({ limit: 50, offset: 0 }), {
      wrapper: makeWrapper(),
    })
    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    expect(requestedUrl()).not.toContain('parsed_show_name')
  })

  test('makes no request while disabled', async () => {
    const { result } = renderHook(
      () => useFiles({ status: 'unmatched', parsedShowName: 'X', limit: 200, offset: 0 }, { enabled: false }),
      { wrapper: makeWrapper() },
    )
    await new Promise((resolve) => setTimeout(resolve, 50))

    expect(fetch).not.toHaveBeenCalled()
    expect(result.current.fetchStatus).toBe('idle')
  })

  test('different parsed names use different cache entries', async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(mockResponse([{ id: 1 }], 1))
      .mockResolvedValueOnce(mockResponse([{ id: 2 }], 1))
    let name = 'Harbor Lights'
    const { result, rerender } = renderHook(
      () => useFiles({ status: 'unmatched', parsedShowName: name, limit: 200, offset: 0 }),
      { wrapper: makeWrapper() },
    )
    await waitFor(() => expect(result.current.data?.data[0]).toMatchObject({ id: 1 }))

    name = 'Northern Reach'
    rerender()
    await waitFor(() => expect(result.current.data?.data[0]).toMatchObject({ id: 2 }))
  })
})

describe('useFiles folder filters', () => {
  test('sends no_parsed_name and folder_path with the other filters', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockResponse([], 0))
    const { result } = renderHook(
      () =>
        useFiles({
          status: 'unmatched',
          noParsedName: true,
          folderPath: '/r/Show',
          limit: 200,
          offset: 0,
        }),
      { wrapper: makeWrapper() },
    )
    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    const params = new URL(requestedUrl(), 'http://localhost').searchParams
    expect(params.get('status')).toBe('unmatched')
    expect(params.get('no_parsed_name')).toBe('true')
    expect(params.get('folder_path')).toBe('/r/Show')
  })

  test('omits both when not provided', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockResponse([], 0))
    const { result } = renderHook(() => useFiles({ limit: 50, offset: 0 }), {
      wrapper: makeWrapper(),
    })
    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    expect(requestedUrl()).not.toContain('no_parsed_name')
    expect(requestedUrl()).not.toContain('folder_path')
  })

  test('different folders use different cache entries', async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(mockResponse([{ id: 1 }], 1))
      .mockResolvedValueOnce(mockResponse([{ id: 2 }], 1))
    let folderPath = '/r/Show'
    const { result, rerender } = renderHook(
      () => useFiles({ status: 'unmatched', noParsedName: true, folderPath, limit: 200, offset: 0 }),
      { wrapper: makeWrapper() },
    )
    await waitFor(() => expect(result.current.data?.data[0]).toMatchObject({ id: 1 }))

    folderPath = '/r/Other'
    rerender()
    await waitFor(() => expect(result.current.data?.data[0]).toMatchObject({ id: 2 }))
  })
})
