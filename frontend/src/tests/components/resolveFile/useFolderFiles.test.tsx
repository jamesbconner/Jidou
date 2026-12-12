import { renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { useFolderFiles } from '@/components/resolveFile/useFolderFiles'
import type { FileRead } from '@/types/api'

function makeWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return ({ children }: { children: React.ReactNode }) =>
    createElement(QueryClientProvider, { client: qc }, children)
}

const originalFetch = globalThis.fetch
beforeEach(() => {
  globalThis.fetch = vi.fn()
})
afterEach(() => {
  globalThis.fetch = originalFetch
  vi.restoreAllMocks()
})

function mockResponse(body: unknown, total: number): Response {
  return {
    ok: true,
    status: 200,
    statusText: '',
    headers: { get: (n: string) => (n.toLowerCase() === 'x-total-count' ? String(total) : null) },
    json: async () => body,
  } as unknown as Response
}

const file = (over: Record<string, unknown> = {}) =>
  ({
    id: 1,
    status: 'unmatched',
    parsed_show_name: null,
    folder_name: 'Show',
    folder_path: '/r/Show',
    original_filename: '05.mkv',
    ...over,
  }) as unknown as FileRead

describe('useFolderFiles', () => {
  test('requests the unnamed unmatched files of the folder, minus the current file', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(
      mockResponse([file(), file({ id: 2 }), file({ id: 3 })], 3),
    )
    const { result } = renderHook(() => useFolderFiles(file()), { wrapper: makeWrapper() })
    await waitFor(() => expect(result.current.files).toHaveLength(2))

    expect(String(vi.mocked(fetch).mock.calls[0][0])).toBe(
      '/api/files?status=unmatched&no_parsed_name=true&folder_path=%2Fr%2FShow&limit=200&offset=0',
    )
    expect(result.current.folderName).toBe('Show')
    expect(result.current.total).toBe(2)
    expect(result.current.active).toBe(true)
    expect([...result.current.checkedIds]).toEqual([2, 3])
  })

  test.each([
    ['has a parsed name', file({ parsed_show_name: 'Harbor Lights' })],
    ['is matched', file({ status: 'matched' })],
    ['has no folder', file({ folder_name: null, folder_path: null })],
  ])('makes no request for a file that %s', async (_label, input) => {
    const { result } = renderHook(() => useFolderFiles(input), { wrapper: makeWrapper() })
    await new Promise((resolve) => setTimeout(resolve, 30))

    expect(result.current.active).toBe(false)
    expect(fetch).not.toHaveBeenCalled()
  })

  test('a parsed name of only spaces counts as no name', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockResponse([], 0))
    const { result } = renderHook(() => useFolderFiles(file({ parsed_show_name: '   ' })), {
      wrapper: makeWrapper(),
    })

    expect(result.current.active).toBe(true)
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1))
  })
})
