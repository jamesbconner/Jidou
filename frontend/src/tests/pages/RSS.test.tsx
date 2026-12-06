import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { createElement } from 'react'
import RSS from '@/pages/RSS'

function makeWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return ({ children }: { children: React.ReactNode }) =>
    createElement(
      QueryClientProvider,
      { client: qc },
      createElement(MemoryRouter, null, children),
    )
}

// vi.spyOn(globalThis, 'fetch') triggers a worker crash on Node >=22.1.x
// (https://github.com/nodejs/node/issues/54735); plain assignment avoids it.
const originalFetch = globalThis.fetch

beforeEach(() => {
  globalThis.fetch = vi.fn()
  window.localStorage.clear()
})

afterEach(() => {
  globalThis.fetch = originalFetch
  vi.restoreAllMocks()
})

function mockResponse(
  body: unknown = null,
  status = 200,
  headers: Record<string, string> = {},
): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    headers: { get: (k: string) => headers[k] ?? null } as unknown as Headers,
    json: async () => body,
    blob: async () => new Blob([JSON.stringify(body)]),
  } as unknown as Response
}

function mockRss({
  importStatus = 200,
  publishStatus = 200,
  downloadStatus = 200,
}: { importStatus?: number; publishStatus?: number; downloadStatus?: number } = {}) {
  vi.mocked(fetch).mockImplementation(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url.includes('/rss/feeds')) return mockResponse([])
    if (url.includes('/rss/subscriptions')) return mockResponse([])
    if (url.includes('/rss/import')) {
      return importStatus === 200
        ? mockResponse({ id: 1 })
        : mockResponse({ detail: 'Celery broker unreachable' }, importStatus)
    }
    if (url.includes('/rss/publish')) {
      return publishStatus === 200
        ? mockResponse({ id: 2 })
        : mockResponse({ detail: 'Celery broker unreachable' }, publishStatus)
    }
    if (url.includes('/rss/download')) {
      return downloadStatus === 200
        ? mockResponse(null, 200, { 'Content-Disposition': 'attachment; filename="yarss2.conf"' })
        : mockResponse({ detail: 'Disk full on remote host' }, downloadStatus)
    }
    return mockResponse([])
  })
}

describe('RSS page — filter persistence', () => {
  test('name search, enabled, and active filter choices persist to localStorage', async () => {
    mockRss()
    render(<RSS />, { wrapper: makeWrapper() })

    await waitFor(() => expect(vi.mocked(fetch).mock.calls.length).toBeGreaterThan(0))

    fireEvent.change(screen.getByPlaceholderText('Search name…'), { target: { value: 'foo' } })
    const [enabledSelect, activeSelect] = screen.getAllByRole('combobox')
    fireEvent.change(enabledSelect, { target: { value: 'enabled' } })
    fireEvent.change(activeSelect, { target: { value: 'inactive' } })

    await waitFor(() => {
      const stored = JSON.parse(window.localStorage.getItem('jidou:rss-filters') ?? '{}')
      expect(stored).toMatchObject({ nameSearch: 'foo', enabledFilter: 'enabled', activeFilter: 'inactive' })
    })
  })
})

describe('RSS page — key (stub) filter', () => {
  function sub(id: number, name: string, remote_key: string | null) {
    return {
      id, name, remote_key, feed_id: null, show_id: null, show: null, active: false,
      enabled_in_config: remote_key !== null, regex_include: null, regex_exclude: null,
      regex_include_ignorecase: true, regex_exclude_ignorecase: true,
      download_location: null, move_completed: null, label: null, last_match: null,
    }
  }

  function mockSubs() {
    const subs = [sub(1, 'Alpha Published', '3'), sub(2, 'Beta Stub', null), sub(3, 'Gamma Published', '7')]
    vi.mocked(fetch).mockImplementation(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.includes('/rss/subscriptions')) return mockResponse(subs)
      return mockResponse([])
    })
  }

  test('"Not published" shows only subscriptions without a remote key; "Has key" the rest', async () => {
    mockSubs()
    render(<RSS />, { wrapper: makeWrapper() })
    await screen.findByText('Beta Stub')
    const keySelect = screen.getByLabelText('Key filter')
    expect(screen.getByRole('option', { name: 'Not published (no key)' })).toBeInTheDocument()
    expect(screen.queryByRole('option', { name: /Stub/ })).not.toBeInTheDocument()

    fireEvent.change(keySelect, { target: { value: 'stub' } })
    expect(screen.getByText('Beta Stub')).toBeInTheDocument()
    expect(screen.queryByText('Alpha Published')).not.toBeInTheDocument()
    expect(screen.queryByText('Gamma Published')).not.toBeInTheDocument()

    fireEvent.change(keySelect, { target: { value: 'keyed' } })
    expect(screen.queryByText('Beta Stub')).not.toBeInTheDocument()
    expect(screen.getByText('Alpha Published')).toBeInTheDocument()
    expect(screen.getByText('Gamma Published')).toBeInTheDocument()
  })

  test('the key filter choice persists to localStorage', async () => {
    mockSubs()
    render(<RSS />, { wrapper: makeWrapper() })
    await screen.findByText('Beta Stub')

    fireEvent.change(screen.getByLabelText('Key filter'), { target: { value: 'stub' } })

    await waitFor(() => {
      const stored = JSON.parse(window.localStorage.getItem('jidou:rss-filters') ?? '{}')
      expect(stored).toMatchObject({ keyFilter: 'stub' })
    })
  })
})

function publishRequests() {
  return vi
    .mocked(fetch)
    .mock.calls.filter(([u, init]) => String(u).includes('/rss/publish') && init?.method === 'POST')
}

describe('RSS page — publish asks for confirmation', () => {
  test('clicking Publish to server opens a dialog and sends nothing yet', async () => {
    mockRss()
    render(<RSS />, { wrapper: makeWrapper() })

    fireEvent.click(await screen.findByRole('button', { name: 'Publish to server' }))

    const dialog = await screen.findByRole('alertdialog', { name: 'Publish to server?' })
    expect(dialog).toHaveTextContent(/YaRSS2 config/)
    expect(dialog).toHaveTextContent(/Deluge/)
    expect(publishRequests()).toHaveLength(0)
  })

  test('Cancel closes the dialog without publishing', async () => {
    mockRss()
    render(<RSS />, { wrapper: makeWrapper() })
    fireEvent.click(await screen.findByRole('button', { name: 'Publish to server' }))

    fireEvent.click(await screen.findByRole('button', { name: 'Cancel' }))

    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    expect(publishRequests()).toHaveLength(0)
  })

  test('confirming publishes exactly once and closes the dialog', async () => {
    mockRss()
    render(<RSS />, { wrapper: makeWrapper() })
    fireEvent.click(await screen.findByRole('button', { name: 'Publish to server' }))

    fireEvent.click(await screen.findByRole('button', { name: 'Publish' }))

    await waitFor(() => expect(publishRequests()).toHaveLength(1))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
  })
})

describe('RSS page — dispatch/download failures surface inline errors', () => {
  test('a failed import dispatch shows an inline error, not silence', async () => {
    mockRss({ importStatus: 500 })
    render(<RSS />, { wrapper: makeWrapper() })

    fireEvent.click(await screen.findByRole('button', { name: 'Import from server' }))

    await waitFor(() => {
      expect(screen.getByText(/Import failed to start/)).toBeInTheDocument()
    })
    expect(screen.getByText(/Celery broker unreachable/)).toBeInTheDocument()
  })

  test('a failed publish dispatch shows an inline error, not silence', async () => {
    mockRss({ publishStatus: 500 })
    render(<RSS />, { wrapper: makeWrapper() })

    fireEvent.click(await screen.findByRole('button', { name: 'Publish to server' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Publish' }))

    await waitFor(() => {
      expect(screen.getByText(/Publish failed to start/)).toBeInTheDocument()
    })
    expect(screen.getByText(/Celery broker unreachable/)).toBeInTheDocument()
  })

  test('a failed download shows an inline error, not silence', async () => {
    mockRss({ downloadStatus: 500 })
    render(<RSS />, { wrapper: makeWrapper() })

    fireEvent.click(await screen.findByRole('button', { name: 'Download' }))

    await waitFor(() => {
      expect(screen.getByText(/Download failed/)).toBeInTheDocument()
    })
    expect(screen.getByText(/Disk full on remote host/)).toBeInTheDocument()
  })
})
