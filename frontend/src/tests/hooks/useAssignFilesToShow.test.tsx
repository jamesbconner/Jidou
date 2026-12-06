import { renderHook, act, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { createElement } from 'react'
import { useAssignFilesToShow, type AssignOutcome } from '@/hooks/useFiles'
import type { FileRead } from '@/types/api'

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const invalidate = vi.spyOn(qc, 'invalidateQueries')
  const wrapper = ({ children }: { children: React.ReactNode }) =>
    createElement(QueryClientProvider, { client: qc }, children)
  return { invalidate, ...renderHook(() => useAssignFilesToShow(), { wrapper }) }
}

// Duck-typed Response (native Response crashes workers on Node >=22.1.x;
// https://github.com/nodejs/node/issues/54735).
function ok(body: unknown): Response {
  return { ok: true, status: 200, statusText: '', json: async () => body } as Response
}
function fail(status: number, detail: string): Response {
  return { ok: false, status, statusText: detail, json: async () => ({ detail }) } as Response
}

const originalFetch = globalThis.fetch
beforeEach(() => {
  globalThis.fetch = vi.fn()
})
afterEach(() => {
  globalThis.fetch = originalFetch
  vi.restoreAllMocks()
})

const file = (id: number, name = `f${id}.mkv`) =>
  ({ id, original_filename: name, status: 'unmatched' }) as unknown as FileRead

function bodies(): unknown[] {
  return vi.mocked(fetch).mock.calls.map((c) => JSON.parse(String((c[1] as RequestInit).body)))
}
function urls(): string[] {
  return vi.mocked(fetch).mock.calls.map((c) => String(c[0]))
}

const tmdbPayload = {
  tmdb_id: 603,
  tmdb_media_type: 'tv',
  local_path: '/media/tv/X',
  content_type: 'tv',
} as const

describe('useAssignFilesToShow', () => {
  test('posts the first file with the original payload, then show_id for the rest, in order', async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(ok({ id: 1, show_id: 42 }))
      .mockResolvedValueOnce(ok({ id: 2, show_id: 42 }))
      .mockResolvedValueOnce(ok({ id: 3, show_id: 42 }))
    const { result } = setup()

    let outcome
    await act(async () => {
      outcome = await result.current.assign({
        file: file(1),
        payload: tmdbPayload,
        others: [file(2), file(3)],
      })
    })

    expect(urls()).toEqual(['/api/files/1/match', '/api/files/2/match', '/api/files/3/match'])
    expect(bodies()).toEqual([tmdbPayload, { show_id: 42 }, { show_id: 42 }])
    expect(outcome).toEqual({ assigned: 3, total: 3, failures: [] })
  })

  test('a library pick sends show_id for every file', async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(ok({ id: 1, show_id: 7 }))
      .mockResolvedValueOnce(ok({ id: 2, show_id: 7 }))
    const { result } = setup()

    await act(async () => {
      await result.current.assign({ file: file(1), payload: { show_id: 7 }, others: [file(2)] })
    })

    expect(bodies()).toEqual([{ show_id: 7 }, { show_id: 7 }])
  })

  test('rejects without further calls or cache invalidation when the first call fails', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(fail(422, 'Show has no local_path'))
    const { result, invalidate } = setup()

    await act(async () => {
      await expect(
        result.current.assign({ file: file(1), payload: tmdbPayload, others: [file(2), file(3)] }),
      ).rejects.toThrow('Show has no local_path')
    })

    expect(fetch).toHaveBeenCalledTimes(1)
    expect(invalidate).not.toHaveBeenCalled()
    expect(result.current.isRunning).toBe(false)
  })

  test('continues after a similar file fails and reports it', async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(ok({ id: 1, show_id: 42 }))
      .mockResolvedValueOnce(fail(409, "Cannot match a file with status 'downloading'"))
      .mockResolvedValueOnce(ok({ id: 3, show_id: 42 }))
    const { result } = setup()

    let outcome
    await act(async () => {
      outcome = await result.current.assign({
        file: file(1),
        payload: { show_id: 42 },
        others: [file(2, 'two.mkv'), file(3)],
      })
    })

    expect(fetch).toHaveBeenCalledTimes(3)
    expect(outcome).toEqual({
      assigned: 2,
      total: 3,
      failures: [{ id: 2, filename: 'two.mkv', message: "Cannot match a file with status 'downloading'" }],
    })
  })

  test('never sends an empty body (a reset) when the first response has no show_id', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(ok({ id: 1, show_id: null }))
    const { result } = setup()

    let outcome: AssignOutcome | undefined
    await act(async () => {
      outcome = await result.current.assign({
        file: file(1),
        payload: tmdbPayload,
        others: [file(2, 'two.mkv')],
      })
    })

    expect(fetch).toHaveBeenCalledTimes(1)
    expect(outcome).toMatchObject({ assigned: 1, total: 2 })
    expect(outcome?.failures[0].id).toBe(2)
  })

  test('invalidates files and shows exactly once, after the last call', async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(ok({ id: 1, show_id: 42 }))
      .mockResolvedValueOnce(ok({ id: 2, show_id: 42 }))
    const { result, invalidate } = setup()

    await act(async () => {
      await result.current.assign({ file: file(1), payload: { show_id: 42 }, others: [file(2)] })
    })

    expect(invalidate).toHaveBeenCalledTimes(2)
    const keys = invalidate.mock.calls.map((c) => (c[0] as { queryKey: readonly string[] }).queryKey[0])
    expect(keys.sort()).toEqual(['files', 'shows'])
  })

  test('progress counts up while running and is null afterwards', async () => {
    let releaseSecond: (r: Response) => void = () => {}
    vi.mocked(fetch)
      .mockResolvedValueOnce(ok({ id: 1, show_id: 42 }))
      .mockImplementationOnce(() => new Promise<Response>((res) => (releaseSecond = res)))
    const { result } = setup()
    expect(result.current.progress).toBeNull()

    let pending!: Promise<unknown>
    act(() => {
      pending = result.current.assign({ file: file(1), payload: { show_id: 42 }, others: [file(2)] })
    })
    await waitFor(() => expect(result.current.progress).toEqual({ done: 1, total: 2 }))
    expect(result.current.isRunning).toBe(true)

    await act(async () => {
      releaseSecond(ok({ id: 2, show_id: 42 }))
      await pending
    })
    expect(result.current.progress).toBeNull()
    expect(result.current.isRunning).toBe(false)
  })
})
