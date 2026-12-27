import { rssKeys } from '@/hooks/useRss'
import { renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { createElement } from 'react'
import {
  useTmdbSearch,
  useLocalShowSearch,
  useSimilarShows,
  useLibraryIndex,
  useCreateShow,
  useDeleteShow,
  useRematchShow,
  useRefreshShowMetadata,
  showKeys,
} from '@/hooks/useShows'
import { dashboardKeys, type RecentQueryParams } from '@/hooks/useDashboard'
import type { ShowList, ShowCreate } from '@/types/api'

function makeWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return ({ children }: { children: React.ReactNode }) =>
    createElement(QueryClientProvider, { client: qc }, children)
}

/** Like makeWrapper(), but returns the QueryClient too so a test can seed
 * cache entries before rendering and inspect invalidation state after. */
function makeWrapperWithClient() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const wrapper = ({ children }: { children: React.ReactNode }) =>
    createElement(QueryClientProvider, { client: qc }, children)
  return { wrapper, qc }
}

const RECENT_PARAMS: RecentQueryParams = { sort: 'tracked', contentType: '', genre: '', limit: 12 }

// vi.spyOn(globalThis, 'fetch') triggers a worker crash on Node >=22.1.x
// (https://github.com/nodejs/node/issues/54735) — property-descriptor
// manipulation on the native fetch/undici binding is implicated. A plain
// assignment achieves the same mockability without touching the native
// descriptor.
const originalFetch = globalThis.fetch

beforeEach(() => {
  globalThis.fetch = vi.fn()
})

afterEach(() => {
  globalThis.fetch = originalFetch
  vi.restoreAllMocks()
})

function mockResponse(body: unknown = null, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as Response
}

function makeShow(overrides: Partial<ShowList> = {}): ShowList {
  return {
    id: 1,
    tmdb_id: 1396,
    title: 'Breaking Bad',
    media_type: 'tv',
    poster_path: null,
    vote_average: null,
    release_date: null,
    original_language: null,
    ...overrides,
  } as ShowList
}

describe('showKeys.search', () => {
  test('includes mediaType in the key so it does not collide with an unfiltered search', () => {
    expect(showKeys.search('breaking bad')).not.toEqual(showKeys.search('breaking bad', 'multi'))
  })

  test('is stable for the same query and mediaType', () => {
    expect(showKeys.search('breaking bad', 'multi')).toEqual(showKeys.search('breaking bad', 'multi'))
  })
})

describe('useTmdbSearch', () => {
  test('omits media_type from the URL when mediaType is not passed', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockResponse({ results: [], total_results: 0, total_pages: 0, page: 1 }))
    renderHook(() => useTmdbSearch('breaking bad'), { wrapper: makeWrapper() })
    await waitFor(() => expect(fetch).toHaveBeenCalled())
    const url = vi.mocked(fetch).mock.calls[0][0] as string
    expect(url).toContain('query=breaking%20bad')
    expect(url).not.toContain('media_type')
  })

  test('includes media_type in the URL when mediaType is passed', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockResponse({ results: [], total_results: 0, total_pages: 0, page: 1 }))
    renderHook(() => useTmdbSearch('breaking bad', 'multi'), { wrapper: makeWrapper() })
    await waitFor(() => expect(fetch).toHaveBeenCalled())
    const url = vi.mocked(fetch).mock.calls[0][0] as string
    expect(url).toContain('media_type=multi')
  })

  test('does not fire below the 2-character minimum', () => {
    renderHook(() => useTmdbSearch('a', 'multi'), { wrapper: makeWrapper() })
    expect(fetch).not.toHaveBeenCalled()
  })
})

describe('useLocalShowSearch', () => {
  test('queries the local /shows/search endpoint, not the TMDB one', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockResponse([]))
    renderHook(() => useLocalShowSearch('  example show ', 8), { wrapper: makeWrapper() })
    await waitFor(() => expect(fetch).toHaveBeenCalled())
    const url = vi.mocked(fetch).mock.calls[0][0] as string
    expect(url).toContain('/shows/search?query=example%20show&limit=8')
    expect(url).not.toContain('/tmdb/')
  })

  test('does not fire below the 2-character minimum', () => {
    renderHook(() => useLocalShowSearch(' a '), { wrapper: makeWrapper() })
    expect(fetch).not.toHaveBeenCalled()
  })
})

describe('useTmdbSearch URL', () => {
  test('targets /shows/tmdb/search', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockResponse({ results: [], total_results: 0, total_pages: 0, page: 1 }))
    renderHook(() => useTmdbSearch('breaking bad'), { wrapper: makeWrapper() })
    await waitFor(() => expect(fetch).toHaveBeenCalled())
    expect(vi.mocked(fetch).mock.calls[0][0] as string).toContain('/shows/tmdb/search?query=')
  })
})

describe('useSimilarShows', () => {
  test('folds the count / includeExternal settings into the query key', () => {
    // Regression: saving similar_titles_count or _include_external must
    // produce a distinct key so the carousel refetches instead of serving
    // the previous list until staleTime expires.
    expect(showKeys.similar(1, 12, true)).not.toEqual(showKeys.similar(1, 20, true))
    expect(showKeys.similar(1, 12, true)).not.toEqual(showKeys.similar(1, 12, false))
    expect(showKeys.similar(1, 12, true)).toEqual(showKeys.similar(1, 12, true))
  })

  test('does not fetch while disabled', () => {
    renderHook(() => useSimilarShows(1, { enabled: false }), { wrapper: makeWrapper() })
    expect(fetch).not.toHaveBeenCalled()
  })

  test('fetches /shows/:id/similar when enabled', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(mockResponse([]))
    renderHook(() => useSimilarShows(1, { enabled: true, count: 12, includeExternal: true }), {
      wrapper: makeWrapper(),
    })
    await waitFor(() => expect(fetch).toHaveBeenCalled())
    expect(vi.mocked(fetch).mock.calls[0][0]).toContain('/shows/1/similar')
  })
})

describe('useLibraryIndex', () => {
  test('does not collide a tv show and a movie sharing the same raw tmdb_id', async () => {
    // TMDB uses separate id namespaces for tv and movie, so a numeric
    // tmdb_id alone is not a unique key across a search result set that can
    // contain both. Regression: a tv show and movie sharing id=1396 must
    // resolve to two distinct index entries, each independently retrievable
    // by its own tmdb_id:media_type key.
    const tvShow = makeShow({ id: 1, tmdb_id: 1396, title: 'Breaking Bad', media_type: 'tv' })
    const movie = makeShow({ id: 2, tmdb_id: 1396, title: 'Coach Carter', media_type: 'movie' })
    vi.mocked(fetch).mockResolvedValueOnce(mockResponse([tvShow, movie]))

    const { result } = renderHook(() => useLibraryIndex(), { wrapper: makeWrapper() })
    await waitFor(() => expect(result.current.size).toBe(2))

    expect(result.current.get('1396:tv')).toEqual(tvShow)
    expect(result.current.get('1396:movie')).toEqual(movie)
  })

  test('is empty before the library list has loaded', () => {
    vi.mocked(fetch).mockImplementation(() => new Promise(() => {}))
    const { result } = renderHook(() => useLibraryIndex(), { wrapper: makeWrapper() })
    expect(result.current.size).toBe(0)
  })
})

// Regression: adding/removing a show must invalidate the Dashboard's
// separate TanStack Query cache namespace (dashboardKeys), not just
// showKeys — otherwise "Recently Added Shows" silently goes stale. See
// https://github.com/jamesbconner/Jidou/issues/350.
describe('useCreateShow', () => {
  test('invalidates dashboard queries in addition to show queries', async () => {
    const { wrapper, qc } = makeWrapperWithClient()
    qc.setQueryData(showKeys.all, [])
    qc.setQueryData(dashboardKeys.recentShows(RECENT_PARAMS), [])

    vi.mocked(fetch).mockResolvedValueOnce(mockResponse(makeShow()))

    const { result } = renderHook(() => useCreateShow(), { wrapper })
    result.current.mutate({ tmdb_id: 1396, media_type: 'tv' } as unknown as ShowCreate)

    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    expect(qc.getQueryState(showKeys.all)?.isInvalidated).toBe(true)
    expect(qc.getQueryState(dashboardKeys.recentShows(RECENT_PARAMS))?.isInvalidated).toBe(true)
  })
})

describe('useDeleteShow', () => {
  test('invalidates dashboard queries in addition to show queries', async () => {
    const { wrapper, qc } = makeWrapperWithClient()
    qc.setQueryData(showKeys.all, [])
    qc.setQueryData(dashboardKeys.recentShows(RECENT_PARAMS), [])

    vi.mocked(fetch).mockResolvedValueOnce(mockResponse(null))

    const { result } = renderHook(() => useDeleteShow(), { wrapper })
    result.current.mutate(1)

    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    expect(qc.getQueryState(showKeys.all)?.isInvalidated).toBe(true)
    expect(qc.getQueryState(dashboardKeys.recentShows(RECENT_PARAMS))?.isInvalidated).toBe(true)
  })
})

// Regression: a rematch can change a show's title/poster/tmdb_id, which is
// exactly what the Dashboard's "Recently Added"/"Recent Episodes" carousels
// cache — the same dashboard cache-namespace gap useCreateShow/useDeleteShow
// were already fixed for. See https://github.com/jamesbconner/Jidou/issues/434.
describe('useRematchShow', () => {
  test('invalidates dashboard queries in addition to show queries', async () => {
    const { wrapper, qc } = makeWrapperWithClient()
    qc.setQueryData(showKeys.all, [])
    qc.setQueryData(showKeys.detail(1), makeShow())
    qc.setQueryData(dashboardKeys.recentShows(RECENT_PARAMS), [])

    vi.mocked(fetch).mockResolvedValueOnce(mockResponse(makeShow()))

    const { result } = renderHook(() => useRematchShow(1), { wrapper })
    result.current.mutate({ tmdbId: 1396, mediaType: 'tv' })

    await waitFor(() => expect(result.current.isSuccess).toBe(true))

    expect(qc.getQueryState(showKeys.all)?.isInvalidated).toBe(true)
    expect(qc.getQueryState(showKeys.detail(1))?.isInvalidated).toBe(true)
    expect(qc.getQueryState(dashboardKeys.recentShows(RECENT_PARAMS))?.isInvalidated).toBe(true)
  })
})

describe('useRefreshShowMetadata', () => {
  test('POSTs to the refresh-metadata endpoint for the given show', async () => {
    const { wrapper } = makeWrapperWithClient()
    vi.mocked(fetch).mockResolvedValueOnce(mockResponse(makeShow()))

    const { result } = renderHook(() => useRefreshShowMetadata(), { wrapper })
    result.current.mutate(7)

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    const [url, init] = vi.mocked(fetch).mock.calls[0]
    expect(String(url)).toContain('/shows/7/refresh-metadata')
    expect(init?.method).toBe('POST')
  })

  test('invalidates show and dashboard queries, since title/poster/status can change', async () => {
    const { wrapper, qc } = makeWrapperWithClient()
    qc.setQueryData(showKeys.all, [])
    qc.setQueryData(showKeys.detail(1), makeShow())
    qc.setQueryData(dashboardKeys.recentShows(RECENT_PARAMS), [])
    vi.mocked(fetch).mockResolvedValueOnce(mockResponse(makeShow()))

    const { result } = renderHook(() => useRefreshShowMetadata(), { wrapper })
    result.current.mutate(1)

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(qc.getQueryState(showKeys.all)?.isInvalidated).toBe(true)
    expect(qc.getQueryState(showKeys.detail(1))?.isInvalidated).toBe(true)
    expect(qc.getQueryState(dashboardKeys.recentShows(RECENT_PARAMS))?.isInvalidated).toBe(true)
  })

  test('invalidates the RSS subscriptions and recommendations, which show the status', async () => {
    const { wrapper, qc } = makeWrapperWithClient()
    qc.setQueryData(rssKeys.subscriptions(), [])
    qc.setQueryData(rssKeys.recommendations(), [])
    vi.mocked(fetch).mockResolvedValueOnce(mockResponse(makeShow()))

    const { result } = renderHook(() => useRefreshShowMetadata(), { wrapper })
    result.current.mutate(1)

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(qc.getQueryState(rssKeys.subscriptions())?.isInvalidated).toBe(true)
    expect(qc.getQueryState(rssKeys.recommendations())?.isInvalidated).toBe(true)
  })

  test('surfaces a failed refresh as an error', async () => {
    const { wrapper } = makeWrapperWithClient()
    vi.mocked(fetch).mockResolvedValueOnce(mockResponse({ detail: 'Failed to refresh' }, 502))

    const { result } = renderHook(() => useRefreshShowMetadata(), { wrapper })
    result.current.mutate(1)

    await waitFor(() => expect(result.current.isError).toBe(true))
  })
})
