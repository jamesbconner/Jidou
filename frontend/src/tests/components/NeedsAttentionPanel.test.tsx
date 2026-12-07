import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { NeedsAttentionPanel } from '@/components/NeedsAttentionPanel'
import type { AdminIssues } from '@/types/api'

const checkedAt = () => new Date(Date.now() - 60_000).toISOString()

const NONE: AdminIssues = {
  files: null,
  shows: null,
  missing_episodes: null,
  orphans: null,
  failed_tasks: null,
  services: null,
  schedules: null,
}

const FULL: AdminIssues = {
  files: { unmatched: 3, errored: 1 },
  shows: { total: 5, no_path: 2, no_content_type: 1, no_episodes: 4 },
  missing_episodes: { episodes: 12, shows: 2 },
  orphans: { records: 4 },
  failed_tasks: { count: 2, latest_type: 'sync', latest_at: checkedAt() },
  services: { failing: [{ name: 'redis', error: 'refused' }], checked_at: checkedAt() },
  schedules: { off: ['sync'] },
}

const ok = (body: unknown): Response =>
  ({ ok: true, status: 200, statusText: '', json: async () => body }) as Response
const failure = (): Response =>
  ({ ok: false, status: 500, statusText: 'Server Error', json: async () => ({}) }) as Response

const originalFetch = globalThis.fetch
beforeEach(() => {
  globalThis.fetch = vi.fn()
})
afterEach(() => {
  globalThis.fetch = originalFetch
})

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <NeedsAttentionPanel />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return { qc, ...view }
}

describe('NeedsAttentionPanel', () => {
  test('renders nothing while loading', () => {
    vi.mocked(fetch).mockReturnValue(new Promise(() => {}))
    const { container } = setup()
    expect(container).toBeEmptyDOMElement()
  })

  test('a failed request shows the retry line, never All clear, and Retry refetches', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(failure())
    setup()
    expect(await screen.findByText("Couldn't check for issues")).toBeInTheDocument()
    expect(screen.queryByText(/all clear/i)).toBeNull()

    vi.mocked(fetch).mockResolvedValueOnce(ok(NONE)).mockResolvedValueOnce(ok(NONE))
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
    await waitFor(() => expect(vi.mocked(fetch)).toHaveBeenCalledTimes(2))
  })

  test('a failed refetch after a success replaces the rows with the retry line', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(ok(FULL))
    const { qc } = setup()
    expect(await screen.findByText('Needs attention')).toBeInTheDocument()

    vi.mocked(fetch).mockResolvedValueOnce(failure())
    await qc.refetchQueries({ queryKey: ['admin', 'issues'] })

    expect(await screen.findByText("Couldn't check for issues")).toBeInTheDocument()
    expect(screen.queryByText('Needs attention')).toBeNull()
    expect(screen.queryByText(/all clear/i)).toBeNull()
  })

  test('renders nothing when every kind is switched off', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(ok(NONE))
    const { container } = setup()
    await waitFor(() => expect(vi.mocked(fetch)).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 0))
    expect(container).toBeEmptyDOMElement()
  })

  test('enabled but empty reads All clear with when the checks last ran', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(
      ok({ ...NONE, files: { unmatched: 0, errored: 0 }, services: { failing: [], checked_at: checkedAt() } }),
    )
    setup()
    expect(await screen.findByText('All clear')).toBeInTheDocument()
    expect(screen.getByText(/Internal checks last ran 1 min ago/)).toBeInTheDocument()
  })

  test('All clear without the services kind omits the ran-at text', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(ok({ ...NONE, files: { unmatched: 0, errored: 0 } }))
    setup()
    expect(await screen.findByText('All clear')).toBeInTheDocument()
    expect(screen.queryByText(/Internal checks last ran/)).toBeNull()
  })

  test('full response: header, rows in order, links and service errors', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(ok(FULL))
    setup()
    expect(await screen.findByText('Needs attention')).toBeInTheDocument()
    expect(screen.getByText('7 issues')).toBeInTheDocument()
    const links = screen.getAllByRole('link')
    expect(links.map((l) => [l.textContent, l.getAttribute('href')])).toEqual([
      ['Resolve in Files', '/files?status=unmatched'],
      ['Resolve in Shows', '/shows?tab=data'],
      ['Resolve in Shows', '/shows?tab=missing'],
      ['Resolve in Shows', '/shows?tab=data'],
      ['Resolve in Tasks', '/tasks?status=failed'],
      ['Check in Services', '/settings?tab=services'],
      ['Resolve in Settings', '/settings?tab=services'],
    ])
    expect(screen.getByText('files unmatched or errored')).toBeInTheDocument()
    expect(screen.getByText('3 unmatched · 1 errored')).toBeInTheDocument()
    expect(screen.getByText('redis: refused')).toBeInTheDocument()
  })

  test('a single row reads 1 issue', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(ok({ ...NONE, orphans: { records: 1 } }))
    setup()
    expect(await screen.findByText('1 issue')).toBeInTheDocument()
    expect(screen.getByText('orphaned tracking record')).toBeInTheDocument()
  })
})

describe('NeedsAttentionPanel dimmed row', () => {
  test('dims only the count, so the detail text and link keep their contrast', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(ok({ ...NONE, schedules: { off: ['sync'] } }))
    setup()
    const link = await screen.findByRole('link', { name: 'Resolve in Settings' })
    const item = link.closest('li') as HTMLElement
    expect(item.className).not.toContain('opacity')
    expect(screen.getByText('Sync').className).not.toContain('opacity')
    expect(screen.getByText('1').className).toContain('opacity-60')
  })
})
