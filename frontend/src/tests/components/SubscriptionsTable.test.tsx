import { render, screen, within, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { createElement } from 'react'
import { SubscriptionsTable } from '@/components/SubscriptionsTable'
import type { RssSubscriptionRead } from '@/types/api'

function wrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return ({ children }: { children: React.ReactNode }) =>
    createElement(QueryClientProvider, { client: qc }, createElement(MemoryRouter, null, children))
}

// Plain assignment instead of vi.spyOn (spyOn on fetch crashes workers on
// Node >=22.1.x: https://github.com/nodejs/node/issues/54735).
const originalFetch = globalThis.fetch
beforeEach(() => {
  globalThis.fetch = vi.fn(async () => ({
    ok: true,
    status: 200,
    statusText: '',
    headers: { get: () => null },
    json: async () => ({}),
  })) as unknown as typeof fetch
})
afterEach(() => {
  globalThis.fetch = originalFetch
  vi.restoreAllMocks()
})

function sub(
  id: number,
  name: string,
  remote_key: string | null,
  enabled_in_config: boolean,
  active: boolean,
): RssSubscriptionRead {
  return {
    id, name, remote_key, enabled_in_config, active, feed_id: null, show_id: null, show: null,
    regex_include: null, regex_exclude: null, regex_include_ignorecase: true,
    regex_exclude_ignorecase: true, download_location: null, move_completed: null, label: null,
    last_match: null,
  } as unknown as RssSubscriptionRead
}

const subs = [
  sub(1, 'Keyed Live', '3', true, true),
  sub(2, 'Keyed Paused', '7', true, false),
  sub(3, 'Stub Not Enabled', null, false, false),
  sub(4, 'Stub Enabled Paused', null, true, false),
  sub(5, 'Stub Enabled Live', null, true, true),
]

function rowOf(name: string): HTMLElement {
  return screen.getByText(name).closest('tr') as HTMLElement
}

function patchRequests() {
  return vi
    .mocked(fetch)
    .mock.calls.filter(([, init]) => init?.method === 'PATCH')
    .map(([u, init]) => ({ url: String(u), body: JSON.parse(String(init?.body)) }))
}

describe('SubscriptionsTable wording', () => {
  test('headers say what each column does', () => {
    render(<SubscriptionsTable subs={subs} feeds={[]} />, { wrapper: wrapper() })

    expect(screen.getByRole('columnheader', { name: 'In config' })).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Downloader' })).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Enabled' })).not.toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Active' })).not.toBeInTheDocument()
  })

  test('a subscription without a server key reads "not published", never "stub"', () => {
    render(<SubscriptionsTable subs={subs} feeds={[]} />, { wrapper: wrapper() })

    expect(within(rowOf('Stub Not Enabled')).getByText('not published')).toBeInTheDocument()
    expect(within(rowOf('Stub Enabled Paused')).getByText('not published')).toBeInTheDocument()
    expect(screen.queryByText('stub')).not.toBeInTheDocument()
    expect(within(rowOf('Keyed Live')).queryByText('not published')).not.toBeInTheDocument()
  })

  test('the not-published tooltip only promises a key when the subscription is in the config', () => {
    render(<SubscriptionsTable subs={subs} feeds={[]} />, { wrapper: wrapper() })

    // In config: publishing gives it a key.
    const inConfig = within(rowOf('Stub Enabled Paused')).getByText('not published').closest('[title]')
    expect(inConfig).toHaveAttribute('title', "Not in the server's config yet. Publish to give it a key.")

    // Left out of the config: Publish would not give it one, so the tooltip says what to do first.
    const leftOut = within(rowOf('Stub Not Enabled')).getByText('not published').closest('[title]')
    expect(leftOut?.getAttribute('title')).toMatch(/Turn on In config/)
    expect(leftOut?.getAttribute('title')).not.toBe("Not in the server's config yet. Publish to give it a key.")
  })

  test.each([
    ['Keyed Live', 'live'],
    ['Keyed Paused', 'paused'],
    ['Stub Enabled Paused', 'paused'],
    ['Stub Enabled Live', 'live after publish'],
  ])('%s shows "%s" in the Downloader column', (name, label) => {
    render(<SubscriptionsTable subs={subs} feeds={[]} />, { wrapper: wrapper() })

    expect(within(rowOf(name)).getByRole('button', { name: new RegExp(`^${label} — click`, 'i') })).toBeInTheDocument()
    expect(within(rowOf(name)).queryByText(/^(active|inactive)$/)).not.toBeInTheDocument()
  })

  test('a stub that is not in the config has no clickable Downloader state', () => {
    render(<SubscriptionsTable subs={subs} feeds={[]} />, { wrapper: wrapper() })

    const row = rowOf('Stub Not Enabled')
    expect(within(row).getByText('not in config')).toBeInTheDocument()
    expect(within(row).queryByRole('button', { name: /— click to (pause|make live)/ })).not.toBeInTheDocument()
  })

  test('clicking live pauses the subscription, and paused makes it live', async () => {
    render(<SubscriptionsTable subs={subs} feeds={[]} />, { wrapper: wrapper() })

    fireEvent.click(within(rowOf('Keyed Live')).getByRole('button', { name: /^live — click/ }))
    await waitFor(() => expect(patchRequests()).toHaveLength(1))
    expect(patchRequests()[0]).toEqual({ url: '/api/rss/subscriptions/1', body: { active: false } })

    fireEvent.click(within(rowOf('Keyed Paused')).getByRole('button', { name: /^paused — click/ }))
    await waitFor(() => expect(patchRequests()).toHaveLength(2))
    expect(patchRequests()[1].body).toEqual({ active: true })
  })
})

describe('SubscriptionsTable row actions', () => {
  const linked = {
    ...sub(9, 'Linked', '1', true, true),
    show_id: 42,
    show: { id: 42, title: 'Linked Show', status: 'Ended', poster_path: null },
  } as RssSubscriptionRead

  const refreshButton = (name: string) => within(rowOf(name)).getByRole('button', { name: /^refresh/i })

  function openMenu(name: string) {
    fireEvent.click(within(rowOf(name)).getByRole('button', { name: `More actions for ${name}` }))
    return within(screen.getByRole('menu'))
  }

  test('Preview is the visible action; Edit and Delete are behind the arrow', () => {
    render(<SubscriptionsTable subs={subs} feeds={[]} />, { wrapper: wrapper() })

    const row = within(rowOf('Stub Not Enabled'))
    expect(row.getByRole('button', { name: 'Preview' })).toBeInTheDocument()
    expect(row.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument()

    const menu = openMenu('Stub Not Enabled')
    expect(menu.getAllByRole('menuitem').map((i) => i.textContent)).toEqual(['Edit', 'Delete'])
  })

  test('Delete is not offered while the subscription is in the config', () => {
    render(<SubscriptionsTable subs={subs} feeds={[]} />, { wrapper: wrapper() })

    const menu = openMenu('Keyed Live')
    expect(menu.getAllByRole('menuitem').map((i) => i.textContent)).toEqual(['Edit'])
  })

  test.each([
    [true, 1],
    [false, 0],
  ])('Delete asks first; confirmed=%s sends %i request', async (confirmed, count) => {
    vi.spyOn(window, 'confirm').mockReturnValue(confirmed)
    render(<SubscriptionsTable subs={subs} feeds={[]} />, { wrapper: wrapper() })

    fireEvent.click(openMenu('Stub Not Enabled').getByRole('menuitem', { name: 'Delete' }))

    expect(window.confirm).toHaveBeenCalledWith('Delete subscription "Stub Not Enabled"?')
    const deletes = () => vi.mocked(fetch).mock.calls.filter(([, init]) => init?.method === 'DELETE')
    await waitFor(() => expect(deletes()).toHaveLength(count))
  })

  test('Refresh is disabled for a subscription with no linked show', () => {
    render(<SubscriptionsTable subs={subs} feeds={[]} />, { wrapper: wrapper() })

    expect(refreshButton('Keyed Live')).toBeDisabled()
    expect(refreshButton('Keyed Live')).toHaveAttribute('title', 'Link a show to refresh its metadata.')
  })

  test('Refresh posts once for the linked show and is disabled while pending', async () => {
    globalThis.fetch = vi.fn(() => new Promise<Response>(() => {})) as unknown as typeof fetch
    render(<SubscriptionsTable subs={[linked]} feeds={[]} />, { wrapper: wrapper() })

    fireEvent.click(refreshButton('Linked'))
    await waitFor(() => expect(refreshButton('Linked')).toBeDisabled())
    fireEvent.click(refreshButton('Linked'))

    expect(vi.mocked(fetch).mock.calls.map(([u, init]) => [String(u), init?.method])).toEqual([
      ['/api/shows/42/refresh-metadata', 'POST'],
    ])
  })

  test('a failed Refresh is reported on its own row', async () => {
    globalThis.fetch = vi.fn(async () => ({
      ok: false,
      status: 502,
      statusText: 'Bad Gateway',
      headers: { get: () => null },
      json: async () => ({ detail: 'Failed to refresh show metadata from TMDB' }),
    })) as unknown as typeof fetch
    const other = { ...linked, id: 10, name: 'Other' }
    render(<SubscriptionsTable subs={[linked, other]} feeds={[]} />, { wrapper: wrapper() })

    fireEvent.click(refreshButton('Linked'))

    await waitFor(() => expect(within(rowOf('Linked')).getByRole('alert')).toHaveTextContent(/from TMDB/))
    expect(within(rowOf('Other')).queryByRole('alert')).not.toBeInTheDocument()
  })

  test('relinking a subscription drops the previous show\'s refresh error', async () => {
    globalThis.fetch = vi.fn(async () => ({
      ok: false,
      status: 502,
      statusText: 'Bad Gateway',
      headers: { get: () => null },
      json: async () => ({ detail: 'Failed to refresh show metadata from TMDB' }),
    })) as unknown as typeof fetch
    const { rerender } = render(<SubscriptionsTable subs={[linked]} feeds={[]} />, { wrapper: wrapper() })
    fireEvent.click(refreshButton('Linked'))
    await waitFor(() => expect(within(rowOf('Linked')).getByRole('alert')).toBeInTheDocument())

    const relinked = { ...linked, show_id: 43, show: { ...linked.show!, id: 43, title: 'Other Show' } }
    rerender(<SubscriptionsTable subs={[relinked]} feeds={[]} />)

    expect(within(rowOf('Linked')).queryByRole('alert')).not.toBeInTheDocument()
  })
})
