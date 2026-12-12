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

function mockResponse(body: unknown, status = 200, total = 0): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    headers: { get: (name: string) => (name.toLowerCase() === 'x-total-count' ? String(total) : null) },
    json: async () => body,
  } as unknown as Response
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

function renderModal(file: FileRead = unmatchedFile, onClose: () => void = () => {}) {
  render(<ResolveFileModal file={file} onClose={onClose} />, { wrapper: makeWrapper() })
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

  test('keeps showing the suggestions until the typed search is ready', async () => {
    mockApi({ suggestions: [tmdbSuggestion], tmdbSearch: found })
    renderModal()
    await screen.findByRole('button', { name: /Example Show/ })

    fireEvent.change(screen.getByPlaceholderText('Search TMDB...'), { target: { value: 'Fo' } })

    // No empty gap while the debounce runs.
    expect(screen.getByRole('button', { name: /Example Show/ })).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: /Found Show/ })).toBeInTheDocument()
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

  test('back to suggestions from TMDB-ID search lands on the suggestions, not a stale text search', async () => {
    mockApi({ suggestions: [tmdbSuggestion], tmdbSearch: found })
    renderModal()
    fireEvent.change(await screen.findByPlaceholderText('Search TMDB...'), { target: { value: 'Fo' } })
    await screen.findByRole('button', { name: /Found Show/ })
    fireEvent.click(screen.getByRole('button', { name: 'search by TMDB ID' }))

    fireEvent.click(screen.getByRole('button', { name: 'back to suggestions' }))

    expect(screen.getByPlaceholderText('Search TMDB...')).toHaveValue('')
    expect(await screen.findByRole('button', { name: /Example Show/ })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Found Show/ })).not.toBeInTheDocument()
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

describe('ResolveFileModal similar files', () => {
  const similar = (id: number) =>
    ({
      id,
      original_filename: `Example.Show.S01E0${id - 99}.mkv`,
      status: 'unmatched',
      parsed_show_name: 'Example Show',
    }) as unknown as FileRead
  const brandNew = { ...tmdbSuggestion, tmdb_id: 900, title: 'Brand New Show' }

  interface SimilarRoutes {
    others?: FileRead[]
    total?: number
    local?: ShowSearchResult[]
    failMatch?: Record<number, { status: number; detail: string }>
    /** Hold match responses for files other than the current one until released. */
    hold?: boolean
    /** Hold the similar-files list response until `releaseFiles` is called. */
    holdFiles?: boolean
    /** The file being resolved; the list route returns it first, as the server does. */
    current?: FileRead
  }

  function mockSimilarApi({
    others = [],
    total,
    local = [],
    failMatch = {},
    hold = false,
    holdFiles = false,
    current = unmatchedFile,
  }: SimilarRoutes) {
    const matches: { id: number; body: Record<string, unknown> }[] = []
    let release: () => void = () => {}
    const gate = new Promise<void>((resolve) => (release = resolve))
    let releaseFiles: () => void = () => {}
    const filesGate = new Promise<void>((resolve) => (releaseFiles = resolve))
    vi.mocked(fetch).mockImplementation(async (input, init) => {
      const url = String(input)
      const match = url.match(/^\/api\/files\/(\d+)\/match$/)
      if (match && init?.method === 'POST') {
        const id = Number(match[1])
        matches.push({ id, body: JSON.parse(String(init.body)) })
        const failure = failMatch[id]
        if (failure) return mockResponse({ detail: failure.detail }, failure.status)
        if (hold && id !== 100) await gate
        return mockResponse({ id, show_id: 42 })
      }
      if (url.startsWith('/api/files?')) {
        if (holdFiles) await filesGate
        // The route returns the current file too: it is unmatched with the same parsed name.
        return mockResponse([current, ...others], 200, total ?? others.length + 1)
      }
      if (url === '/api/config') return mockResponse(config)
      if (url.startsWith('/api/shows/search?')) return mockResponse(local)
      if (url.startsWith('/api/shows/index')) return mockResponse([])
      if (url === '/api/files/100/tmdb-suggestions') {
        return mockResponse({ query: 'Example Show', results: [brandNew] })
      }
      return mockResponse([])
    })
    return { matches, release: () => release(), releaseFiles: () => releaseFiles() }
  }

  async function pickBrandNew() {
    fireEvent.click(await screen.findByRole('button', { name: /Brand New Show/ }))
    await screen.findByPlaceholderText('Show Name')
  }

  function filesRequests(): string[] {
    return vi
      .mocked(fetch)
      .mock.calls.map(([u]) => String(u))
      .filter((u) => u.startsWith('/api/files?'))
  }

  test('requests the other unmatched files with the same parsed name', async () => {
    mockSimilarApi({ others: [similar(101)] })
    renderModal()
    await screen.findByText(/Also assign 1 other file parsed as/)

    expect(filesRequests()).toEqual([
      '/api/files?status=unmatched&parsed_show_name=Example+Show&limit=200&offset=0',
    ])
  })

  test('makes no files request and shows no offer when the file has no parsed name', async () => {
    mockSimilarApi({ others: [similar(101)] })
    renderModal({ ...unmatchedFile, parsed_show_name: null } as FileRead)
    await screen.findByRole('button', { name: /Brand New Show/ })

    expect(filesRequests()).toEqual([])
    expect(screen.queryByText(/Also assign/)).not.toBeInTheDocument()
  })

  test('shows no offer when no other file matches', async () => {
    mockSimilarApi({ others: [] })
    renderModal()
    await screen.findByRole('button', { name: /Brand New Show/ })

    await waitFor(() => expect(filesRequests()).toHaveLength(1))
    expect(screen.queryByText(/Also assign/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Confirm match' })).toBeInTheDocument()
  })

  test('cannot confirm until the similar files have loaded, so none are silently skipped', async () => {
    const { matches, releaseFiles } = mockSimilarApi({ others: [similar(101)], holdFiles: true })
    renderModal()
    await pickBrandNew()
    expect(screen.getByRole('button', { name: 'Confirm match' })).toBeDisabled()

    releaseFiles()

    await screen.findByText(/Also assign 1 other file/)
    const confirm = screen.getByRole('button', { name: 'Confirm match for 2 files' })
    expect(confirm).toBeEnabled()
    fireEvent.click(confirm)
    await waitFor(() => expect(matches.map((m) => m.id)).toEqual([100, 101]))
  })

  test('lists the other files and counts them in the confirm label', async () => {
    mockSimilarApi({ others: [similar(101), similar(102)] })
    renderModal()
    await screen.findByText(/Also assign 2 other files parsed as/)
    await pickBrandNew()

    expect(screen.getByRole('button', { name: 'Confirm match for 3 files' })).toBeEnabled()
  })

  test('says how many are listed when the server has more', async () => {
    mockSimilarApi({ others: [similar(101), similar(102)], total: 341 })
    renderModal()

    expect(await screen.findByText(/2 of 340/)).toBeInTheDocument()
  })

  test('unchecking every similar file returns to a single match with one request', async () => {
    const { matches } = mockSimilarApi({ others: [similar(101), similar(102)] })
    renderModal()
    fireEvent.click(await screen.findByRole('checkbox', { name: /Also assign 2 other files/ }))
    await pickBrandNew()

    fireEvent.click(screen.getByRole('button', { name: 'Confirm match' }))

    await waitFor(() => expect(matches).toHaveLength(1))
    expect(matches[0].id).toBe(100)
  })

  test('sends the TMDB payload once, then show_id for each checked file, in order', async () => {
    const { matches } = mockSimilarApi({ others: [similar(101), similar(102)] })
    const onClose = vi.fn()
    renderModal(unmatchedFile, onClose)
    await screen.findByText(/Also assign 2 other files/)
    await pickBrandNew()

    fireEvent.click(screen.getByRole('button', { name: 'Confirm match for 3 files' }))

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
    expect(matches.map((m) => m.id)).toEqual([100, 101, 102])
    expect(matches[0].body).toMatchObject({ tmdb_id: 900, local_path: '/media/anime/Brand New Show' })
    expect(matches[1].body).toEqual({ show_id: 42 })
    expect(matches[2].body).toEqual({ show_id: 42 })
  })

  test('a library pick sends show_id for every file', async () => {
    const { matches } = mockSimilarApi({ others: [similar(101)], local: [localShow] })
    const onClose = vi.fn()
    renderModal(unmatchedFile, onClose)
    fireEvent.click(await screen.findByText('Example Show (2019)'))
    await screen.findByText(/Also assign 1 other file/)

    fireEvent.click(screen.getByRole('button', { name: 'Confirm match for 2 files' }))

    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
    expect(matches.map((m) => m.body)).toEqual([{ show_id: 7 }, { show_id: 42 }])
  })

  test('a first-file failure shows the error and sends no more requests', async () => {
    const { matches } = mockSimilarApi({
      others: [similar(101)],
      failMatch: { 100: { status: 422, detail: 'Show has no local_path' } },
    })
    const onClose = vi.fn()
    renderModal(unmatchedFile, onClose)
    await screen.findByText(/Also assign 1 other file/)
    await pickBrandNew()

    fireEvent.click(screen.getByRole('button', { name: 'Confirm match for 2 files' }))

    expect(await screen.findByText('Show has no local_path')).toBeInTheDocument()
    expect(matches.map((m) => m.id)).toEqual([100])
    expect(onClose).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Confirm match for 2 files' })).toBeEnabled()
  })

  test('a later failure keeps the dialog open with the result panel', async () => {
    mockSimilarApi({
      others: [similar(101), similar(102)],
      failMatch: { 101: { status: 409, detail: "Cannot match a file with status 'downloading'" } },
    })
    const onClose = vi.fn()
    renderModal(unmatchedFile, onClose)
    await screen.findByText(/Also assign 2 other files/)
    await pickBrandNew()

    fireEvent.click(screen.getByRole('button', { name: 'Confirm match for 3 files' }))

    expect(await screen.findByText('Assigned 2 of 3 files.')).toBeInTheDocument()
    expect(screen.getByText('Example.Show.S01E02.mkv', { selector: 'div' })).toBeInTheDocument()
    expect(screen.getByText("Cannot match a file with status 'downloading'")).toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  test('Escape, Cancel, the close button and the backdrop are ignored while the sequence runs', async () => {
    const { matches, release } = mockSimilarApi({ others: [similar(101)], hold: true })
    const onClose = vi.fn()
    renderModal(unmatchedFile, onClose)
    await screen.findByText(/Also assign 1 other file/)
    await pickBrandNew()

    fireEvent.click(screen.getByRole('button', { name: 'Confirm match for 2 files' }))
    expect(await screen.findByRole('button', { name: /Assigning 1 of 2/ })).toBeDisabled()
    await waitFor(() => expect(matches).toHaveLength(2))

    fireEvent.keyDown(document, { key: 'Escape' })
    fireEvent.click(screen.getByRole('button', { name: 'Close dialog' }))
    fireEvent.click(screen.getByRole('dialog'))
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled()
    expect(onClose).not.toHaveBeenCalled()

    release()
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
  })

  describe('folder group', () => {
    const folderFile = {
      id: 100,
      original_filename: '05.mkv',
      status: 'unmatched',
      parsed_show_name: null,
      folder_name: 'Show',
      folder_path: '/r/Show',
    } as unknown as FileRead
    const inFolder = (id: number) =>
      ({
        id,
        original_filename: `${id - 99 + 5}.mkv`,
        status: 'unmatched',
        parsed_show_name: null,
        folder_name: 'Show',
        folder_path: '/r/Show',
      }) as unknown as FileRead

    test('offers the other unnamed files of the folder and asks only for that folder', async () => {
      mockSimilarApi({ current: folderFile, others: [inFolder(101), inFolder(102)] })
      renderModal(folderFile)

      await screen.findByText(/Also assign 2 other unmatched files in the folder “Show”/)
      expect(filesRequests()).toEqual([
        '/api/files?status=unmatched&no_parsed_name=true&folder_path=%2Fr%2FShow&limit=200&offset=0',
      ])
    })

    test('shows the unchecked remember checkbox even when no other file is in the folder', async () => {
      mockSimilarApi({ current: folderFile, others: [] })
      renderModal(folderFile)

      const box = await screen.findByRole('checkbox', { name: /Remember the folder “Show” for this show/ })
      expect(box).not.toBeChecked()
      expect(screen.queryByText(/Also assign/)).not.toBeInTheDocument()
    })

    test('a file with a parsed name gets the parsed-name offer and no remember checkbox', async () => {
      mockSimilarApi({ others: [similar(101)] })
      renderModal({ ...unmatchedFile, folder_name: 'Show', folder_path: '/r/Show' } as FileRead)

      await screen.findByText(/Also assign 1 other file parsed as/)
      expect(screen.queryByRole('checkbox', { name: /Remember the folder/ })).not.toBeInTheDocument()
      expect(filesRequests()[0]).toContain('parsed_show_name=Example+Show')
    })

    test('a file with no folder shows neither offer nor checkbox', async () => {
      mockSimilarApi({ others: [] })
      renderModal({ ...folderFile, folder_name: null, folder_path: null } as FileRead)
      await screen.findByRole('button', { name: /Brand New Show/ })

      expect(filesRequests()).toEqual([])
      expect(screen.queryByRole('checkbox', { name: /Remember the folder/ })).not.toBeInTheDocument()
    })

    test('confirming with the box checked sends remember_folder once, then show_id for the rest', async () => {
      const { matches } = mockSimilarApi({
        current: folderFile,
        others: [inFolder(101), inFolder(102)],
      })
      const onClose = vi.fn()
      renderModal(folderFile, onClose)
      await screen.findByText(/Also assign 2 other unmatched files/)
      await pickBrandNew()
      fireEvent.click(screen.getByRole('checkbox', { name: /Remember the folder “Show”/ }))

      fireEvent.click(screen.getByRole('button', { name: 'Confirm match for 3 files' }))

      await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
      expect(matches.map((m) => m.id)).toEqual([100, 101, 102])
      expect(matches[0].body).toMatchObject({ tmdb_id: 900, remember_folder: true })
      expect(matches[1].body).toEqual({ show_id: 42 })
      expect(matches[2].body).toEqual({ show_id: 42 })
    })

    test('confirming with the box unchecked sends no remember_folder key', async () => {
      const { matches } = mockSimilarApi({ current: folderFile, others: [] })
      const onClose = vi.fn()
      renderModal(folderFile, onClose)
      await pickBrandNew()

      fireEvent.click(screen.getByRole('button', { name: 'Confirm match' }))

      await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
      expect(matches[0].body).not.toHaveProperty('remember_folder')
    })

    test('a library pick also carries remember_folder when checked', async () => {
      const { matches } = mockSimilarApi({ current: folderFile, others: [], local: [localShow] })
      const onClose = vi.fn()
      renderModal(folderFile, onClose)
      // A file with no name has no automatic library suggestion; the operator searches.
      fireEvent.change(await screen.findByPlaceholderText('Search TMDB...'), {
        target: { value: 'Example' },
      })
      fireEvent.click(await screen.findByText('Example Show (2019)'))
      fireEvent.click(await screen.findByRole('checkbox', { name: /Remember the folder “Show”/ }))

      fireEvent.click(screen.getByRole('button', { name: 'Confirm match' }))

      await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1))
      expect(matches[0].body).toEqual({ show_id: 7, remember_folder: true })
    })
  })
})
