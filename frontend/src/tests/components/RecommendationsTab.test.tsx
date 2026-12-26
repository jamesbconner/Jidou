import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { RecommendationsTab } from '@/components/RecommendationsTab'
import { mockResponse } from '../helpers/dom'

const originalFetch = globalThis.fetch
beforeEach(() => {
  globalThis.fetch = vi.fn()
})
afterEach(() => {
  globalThis.fetch = originalFetch
  vi.restoreAllMocks()
})

function renderTab() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <RecommendationsTab />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function mockApi(syncStatus = 200): string[] {
  const log: string[] = []
  vi.mocked(fetch).mockImplementation(async (input, init) => {
    const url = String(input)
    const method = init?.method ?? 'GET'
    log.push(`${method} ${url}`)
    if (method === 'POST' && url.includes('/rss/subscriptions/recommendations/sync'))
      return syncStatus === 200
        ? mockResponse({ shows_checked: 3, shows_updated: 2, shows_failed: 1 })
        : mockResponse({ detail: 'boom' }, syncStatus)
    return mockResponse([])
  })
  return log
}

describe('RecommendationsTab: Sync shows', () => {
  test('posts the sync, refetches recommendations and reports the outcome', async () => {
    const log = mockApi()
    renderTab()
    fireEvent.click(await screen.findByRole('button', { name: 'Sync shows' }))

    expect(await screen.findByRole('status')).toHaveTextContent(
      'Synced 2 of 3 shows (1 failed — see logs).',
    )
    const recFetches = log.filter((l) => l === 'GET /api/rss/subscriptions/recommendations')
    expect(recFetches.length).toBeGreaterThanOrEqual(2)
    expect(log).toContain('POST /api/rss/subscriptions/recommendations/sync')
  })

  test('Bypass cache toggle adds bypass_cache=true to the sync request', async () => {
    const log = mockApi()
    renderTab()
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Bypass cache' }))
    fireEvent.click(screen.getByRole('button', { name: 'Sync shows' }))

    await screen.findByRole('status')
    expect(log).toContain('POST /api/rss/subscriptions/recommendations/sync?bypass_cache=true')
  })

  test('shows an actionable error when the sync fails', async () => {
    mockApi(502)
    renderTab()
    fireEvent.click(await screen.findByRole('button', { name: 'Sync shows' }))

    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Could not sync shows'))
  })

  test('refetches recommendations even when the sync fails (partial progress is committed)', async () => {
    const log = mockApi(502)
    renderTab()
    fireEvent.click(await screen.findByRole('button', { name: 'Sync shows' }))

    await screen.findByRole('alert')
    await waitFor(() =>
      expect(
        log.filter((l) => l === 'GET /api/rss/subscriptions/recommendations').length,
      ).toBeGreaterThanOrEqual(2),
    )
  })
})
