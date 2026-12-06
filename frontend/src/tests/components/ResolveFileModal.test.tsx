import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { createElement } from 'react'
import { ResolveFileModal } from '@/components/ResolveFileModal'
import type { FileRead, ShowList, ShowSearchResult } from '@/types/api'

function makeWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return ({ children }: { children: React.ReactNode }) =>
    createElement(QueryClientProvider, { client: qc }, children)
}

// vi.spyOn(globalThis, 'fetch') triggers a worker crash on Node >=22.1.x
// (https://github.com/nodejs/node/issues/54735); plain assignment avoids it.
const originalFetch = globalThis.fetch

beforeEach(() => {
  globalThis.fetch = vi.fn()
})

afterEach(() => {
  globalThis.fetch = originalFetch
  vi.restoreAllMocks()
})

function mockResponse(body: unknown, status = 200): Response {
  return { ok: status >= 200 && status < 300, status, statusText: '', json: async () => body } as Response
}

const unmatchedFile = {
  id: 100,
  original_filename: 'Example.Show.S01E01.mkv',
  status: 'unmatched',
  parsed_show_name: 'Example Show',
} as unknown as FileRead

const config = {
  media_paths: {
    tv: { container: '/media/tv', host: '/mnt/tv' },
    anime: { container: '/media/anime', host: '/mnt/anime' },
    movie: { container: '/media/movies', host: '/mnt/movies' },
  },
}

// A remake whose folder carries a year suffix that the TMDB title does not.
const localShow: ShowSearchResult = {
  id: 7,
  tmdb_id: 700,
  title: 'Example Show',
  media_type: 'tv',
  content_type: 'anime',
  local_path: '/media/anime/Example Show (2019)',
  release_date: '2019-04-01',
  matched_on: 'title',
}

const tmdbSuggestion = {
  tmdb_id: 700,
  title: 'Example Show',
  media_type: 'tv',
  overview: '',
  poster_path: null,
  first_air_date: '2019-04-01',
  vote_average: 7,
}

interface Routes {
  local?: ShowSearchResult[]
  library?: Partial<ShowList>[]
  suggestions?: unknown[]
  tmdbSearch?: unknown[]
}

function mockApi({ local = [], library = [], suggestions = [], tmdbSearch = [] }: Routes) {
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    const url = String(input)
    if (url.startsWith('/api/shows/tmdb/search')) return mockResponse({ results: tmdbSearch })
    if (init?.method === 'POST' && url === '/api/files/100/match') return mockResponse({ id: 100 })
    if (url === '/api/config') return mockResponse(config)
    if (url.startsWith('/api/shows/search?')) return mockResponse(local)
    if (url.startsWith('/api/shows/index')) return mockResponse(library)
    if (url === '/api/files/100/tmdb-suggestions') {
      return mockResponse({ query: 'Example Show', results: suggestions })
    }
    return mockResponse([])
  })
}

function postedMatchBody(): Record<string, unknown> | null {
  const call = vi
    .mocked(fetch)
    .mock.calls.find(([u, i]) => String(u) === '/api/files/100/match' && i?.method === 'POST')
  return call ? JSON.parse(String(call[1]?.body)) : null
}

function renderModal(file: FileRead = unmatchedFile) {
  render(<ResolveFileModal file={file} onClose={() => {}} />, { wrapper: makeWrapper() })
}

function tmdbSearchCalls(): string[] {
  return vi
    .mocked(fetch)
    .mock.calls.map(([u]) => String(u))
    .filter((u) => u.includes('/tmdb/search'))
}

describe('ResolveFileModal local + TMDB matching', () => {
  test('lists local library matches and assigns by show_id using the existing folder', async () => {
    mockApi({ local: [localShow] })
    renderModal()

    fireEvent.click(await screen.findByText('Example Show (2019)'))

    // The existing, year-suffixed folder is shown and cannot be edited away.
    expect(await screen.findByText('/mnt/anime/Example Show (2019)', { selector: 'div.break-all' })).toBeInTheDocument()
    expect(screen.queryByPlaceholderText('Show Name')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Confirm match' }))
    await waitFor(() => expect(postedMatchBody()).not.toBeNull())
    expect(postedMatchBody()).toEqual({ show_id: 7 })
  })

  test('a TMDB pick that is already in the library reuses the existing folder', async () => {
    mockApi({
      suggestions: [tmdbSuggestion],
      library: [
        { id: 7, tmdb_id: 700, media_type: 'tv', title: 'Example Show', local_path: '/media/anime/Example Show (2019)' },
      ],
    })
    renderModal()

    fireEvent.click(await screen.findByRole('button', { name: /Example Show/ }))

    expect(await screen.findByText(/Already in your library as/)).toBeInTheDocument()
    expect(screen.queryByPlaceholderText('Show Name')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Confirm match' }))
    await waitFor(() => expect(postedMatchBody()).not.toBeNull())
    // show_id, not tmdb_id/local_path: the derived "Example Show" folder is never sent.
    expect(postedMatchBody()).toEqual({ show_id: 7 })
  })

  test('a TMDB pick that is not in the library still derives a folder from the title', async () => {
    mockApi({ suggestions: [{ ...tmdbSuggestion, tmdb_id: 900, title: 'Brand New Show' }] })
    renderModal()

    fireEvent.click(await screen.findByRole('button', { name: /Brand New Show/ }))
    const folder = await screen.findByPlaceholderText('Show Name')
    expect(folder).toHaveValue('Brand New Show')

    fireEvent.click(screen.getByRole('button', { name: 'Confirm match' }))
    await waitFor(() => expect(postedMatchBody()).not.toBeNull())
    expect(postedMatchBody()).toMatchObject({
      tmdb_id: 900,
      tmdb_media_type: 'tv',
      local_path: '/media/anime/Brand New Show',
    })
    expect(postedMatchBody()).not.toHaveProperty('show_id')
  })

  test('a local show with no folder cannot be confirmed', async () => {
    mockApi({ local: [{ ...localShow, local_path: null }] })
    renderModal()

    fireEvent.click(await screen.findByText('Example Show (2019)'))

    expect(await screen.findByText(/has no local path/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Confirm match' })).toBeDisabled()
  })

  test('shows the library section above the TMDB search controls and results', async () => {
    mockApi({ local: [localShow], suggestions: [{ ...tmdbSuggestion, tmdb_id: 900, title: 'Brand New Show' }] })
    renderModal()

    const library = await screen.findByText('In your library')
    const tmdbLabel = screen.getByText('Search TMDB')
    const tmdbResult = await screen.findByRole('button', { name: /Brand New Show/ })

    // The library block must come first, so it never splits the TMDB label
    // from the TMDB links/results that belong to it.
    expect(library.compareDocumentPosition(tmdbLabel) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(library.compareDocumentPosition(tmdbResult) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    const searchBox = screen.getByPlaceholderText('Search TMDB...')
    expect(library.compareDocumentPosition(searchBox) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
})

describe('ResolveFileModal always-visible search', () => {
  const found = [
    { id: 11, name: 'Found Show', media_type: 'tv', overview: 'o', poster_path: null, first_air_date: '2020-01-01', vote_average: 1 },
  ]

  test('has no refine search link and shows an empty Search TMDB box', async () => {
    mockApi({ suggestions: [tmdbSuggestion] })
    renderModal()

    expect(await screen.findByPlaceholderText('Search TMDB...')).toHaveValue('')
    expect(screen.queryByRole('button', { name: 'refine search' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'search by TMDB ID' })).toBeInTheDocument()
  })

  test('typing one character makes no TMDB search request', async () => {
    mockApi({ suggestions: [tmdbSuggestion] })
    renderModal()

    fireEvent.change(await screen.findByPlaceholderText('Search TMDB...'), { target: { value: 'A' } })
    await new Promise((resolve) => setTimeout(resolve, 450))

    expect(tmdbSearchCalls()).toEqual([])
    expect(screen.getByRole('button', { name: /Example Show/ })).toBeInTheDocument()
  })

  test('typing two characters searches after the debounce and replaces the suggestions', async () => {
    mockApi({ suggestions: [tmdbSuggestion], tmdbSearch: found })
    renderModal()
    await screen.findByRole('button', { name: /Example Show/ })

    fireEvent.change(screen.getByPlaceholderText('Search TMDB...'), { target: { value: 'Fo' } })

    expect(await screen.findByRole('button', { name: /Found Show/ })).toBeInTheDocument()
    expect(tmdbSearchCalls()).toEqual(['/api/shows/tmdb/search?query=Fo&media_type=multi'])
    expect(screen.queryByRole('button', { name: /Example Show/ })).not.toBeInTheDocument()
  })

  test('clearing the box returns to the suggestions', async () => {
    mockApi({ suggestions: [tmdbSuggestion], tmdbSearch: found })
    renderModal()
    await screen.findByRole('button', { name: /Example Show/ })
    const box = screen.getByPlaceholderText('Search TMDB...')
    fireEvent.change(box, { target: { value: 'Fo' } })
    await screen.findByRole('button', { name: /Found Show/ })

    fireEvent.change(box, { target: { value: '' } })

    expect(await screen.findByRole('button', { name: /Example Show/ })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Found Show/ })).not.toBeInTheDocument()
  })

  test('search by TMDB ID swaps the text box for the id box and back', async () => {
    mockApi({ suggestions: [tmdbSuggestion] })
    renderModal()

    fireEvent.click(await screen.findByRole('button', { name: 'search by TMDB ID' }))
    expect(screen.getByPlaceholderText('TMDB ID, e.g. 1668')).toBeInTheDocument()
    expect(screen.queryByPlaceholderText('Search TMDB...')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'back to suggestions' }))
    expect(screen.getByPlaceholderText('Search TMDB...')).toHaveValue('')
  })

  test("shows the file's error message in the file info", async () => {
    mockApi({})
    renderModal({
      ...unmatchedFile,
      error_message: "No show found for parsed name 'example show'",
    } as FileRead)

    expect(await screen.findByText("No show found for parsed name 'example show'")).toBeInTheDocument()
  })
})
