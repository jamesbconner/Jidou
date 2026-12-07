import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import type { ReactNode } from 'react'
import Dashboard from '@/pages/Dashboard'

// jsdom has no layout, so recharts renders nothing; stub the chart primitives and
// record the tooltip formatters so the series label can be asserted.
const formatters: Array<(v: number) => unknown[]> = []
vi.mock('recharts', () => {
  const Pass = ({ children }: { children?: ReactNode }) => <div>{children}</div>
  const Nothing = () => null
  return {
    ResponsiveContainer: Pass,
    BarChart: Pass,
    PieChart: Pass,
    Pie: Pass,
    Bar: Nothing,
    Cell: Nothing,
    XAxis: Nothing,
    YAxis: Nothing,
    Tooltip: ({ formatter }: { formatter: (v: number) => unknown[] }) => {
      formatters.push(formatter)
      return null
    },
  }
})

const STATS = {
  shows: 10,
  episodes_tracked: 90,
  episodes_total: 100,
  files_added_1d: 1,
  files_added_7d: 2,
  files_added_30d: 3,
  files_needs_attention: 7,
  dq_total: 2,
  dq_no_path: 1,
  dq_no_content_type: 1,
  dq_no_episodes: 0,
}

const ISSUES = {
  files: { unmatched: 2, errored: 0 },
  shows: null,
  missing_episodes: null,
  orphans: null,
  failed_tasks: null,
  services: null,
  schedules: null,
}

const ok = (body: unknown): Response =>
  ({ ok: true, status: 200, statusText: '', json: async () => body }) as Response
const failure = (): Response =>
  ({ ok: false, status: 500, statusText: 'Server Error', json: async () => ({}) }) as Response

function mockApi(opts: { settings?: Record<string, unknown> | 'pending'; issues?: 'fail' } = {}) {
  vi.mocked(fetch).mockImplementation(async (input) => {
    const url = String(input)
    if (url.endsWith('/admin/issues')) return opts.issues === 'fail' ? failure() : ok(ISSUES)
    if (url.endsWith('/admin/stats')) return ok(STATS)
    if (url.includes('/admin/stats/')) return ok([])
    if (url.endsWith('/settings')) {
      return opts.settings === 'pending' ? new Promise<Response>(() => {}) : ok(opts.settings ?? {})
    }
    if (url.includes('/tasks')) return ok([])
    return ok([])
  })
}

const originalFetch = globalThis.fetch
beforeEach(() => {
  formatters.length = 0
  globalThis.fetch = vi.fn()
})
afterEach(() => {
  globalThis.fetch = originalFetch
})

function renderDashboard() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const before = (a: HTMLElement, b: HTMLElement) =>
  Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING)

describe('Dashboard layout', () => {
  test('order: Needs attention, Metrics, Recently added, Active Tasks', async () => {
    mockApi()
    renderDashboard()
    const panel = await screen.findByText('Needs attention')
    const metrics = await screen.findByText('Shows in Library')
    const recent = screen.getByRole('heading', { name: 'Recently added' })
    const tasks = screen.getByRole('heading', { name: 'Active Tasks' })
    expect(before(panel, metrics)).toBe(true)
    expect(before(metrics, recent)).toBe(true)
    expect(before(recent, tasks)).toBe(true)
  })

  test('the two attention cards are gone and the three metric cards remain', async () => {
    mockApi()
    renderDashboard()
    await screen.findByText('Shows in Library')
    expect(screen.getByText('Episodes Tracked', { selector: 'p' })).toBeInTheDocument()
    expect(screen.getByText('Newly Tracked')).toBeInTheDocument()
    expect(screen.queryByText('Files Need Attention')).toBeNull()
    expect(screen.queryByText('Shows Need Attention')).toBeNull()
  })

  test('the bar chart tooltip names its series Episodes', async () => {
    mockApi()
    renderDashboard()
    await screen.findByText('Shows in Library')
    expect(formatters[0](3)).toEqual([3, 'Episodes'])
  })

  test('the rest of the page renders when the issues request fails', async () => {
    mockApi({ issues: 'fail' })
    renderDashboard()
    expect(await screen.findByText("Couldn't check for issues")).toBeInTheDocument()
    expect(screen.getByText('Shows in Library')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Active Tasks' })).toBeInTheDocument()
  })
})

describe('Dashboard Recently added', () => {
  const headings = () =>
    screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)

  test.each([
    ['both off', { recent_movies_enabled: false, recent_episodes_enabled: false }, ['Recently Added Shows']],
    [
      'only movies',
      { recent_movies_enabled: true, recent_episodes_enabled: false },
      ['Recently Added Shows', 'Recently Added Movies'],
    ],
    [
      'only episodes',
      { recent_movies_enabled: false, recent_episodes_enabled: true },
      ['Recently Added Shows', 'Recently Added Episodes'],
    ],
    [
      'both on',
      { recent_movies_enabled: true, recent_episodes_enabled: true },
      ['Recently Added Shows', 'Recently Added Movies', 'Recently Added Episodes'],
    ],
  ])('%s', async (_name, settings, expected) => {
    mockApi({ settings })
    renderDashboard()
    await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([u]) => String(u).endsWith('/settings'))).toBe(true))
    await waitFor(() => expect(headings()).toEqual(expected))
  })

  test('all three render while settings are still loading', async () => {
    mockApi({ settings: 'pending' })
    renderDashboard()
    await screen.findByText('Shows in Library')
    expect(headings()).toEqual([
      'Recently Added Shows',
      'Recently Added Movies',
      'Recently Added Episodes',
    ])
  })

  test('the three rails share one card', async () => {
    mockApi({ settings: 'pending' })
    renderDashboard()
    const card = (await screen.findByRole('heading', { name: 'Recently added' })).closest('section')
    expect(card).not.toBeNull()
    expect(card?.querySelectorAll('h3')).toHaveLength(3)
  })
})
