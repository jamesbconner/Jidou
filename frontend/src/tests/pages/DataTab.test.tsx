import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { createElement } from 'react'
import { DataTab, type DataTabProps } from '@/pages/settings/DataTab'

function makeWrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return ({ children }: { children: React.ReactNode }) =>
    createElement(QueryClientProvider, { client: qc }, children)
}

// Plain assignment instead of vi.spyOn: spyOn on fetch crashes workers on
// Node >=22.1.x (https://github.com/nodejs/node/issues/54735).
const originalFetch = globalThis.fetch
beforeEach(() => {
  globalThis.fetch = vi.fn(async () => ({
    ok: true,
    status: 200,
    statusText: '',
    headers: { get: () => null },
    json: async () => ({ id: 1, status: 'pending', task_type: 'import' }),
  })) as unknown as typeof fetch
})
afterEach(() => {
  globalThis.fetch = originalFetch
  vi.restoreAllMocks()
})

const idle = { mutate: vi.fn(), isPending: false, isError: false, error: null }
const triggers = { dryRun: idle, live: idle } as unknown as DataTabProps['seed']

function renderTab() {
  render(<DataTab seed={triggers} backfill={triggers} />, { wrapper: makeWrapper() })
}

function importRequests() {
  return vi
    .mocked(fetch)
    .mock.calls.filter(([u, init]) => String(u).includes('/import/database') && init?.method === 'POST')
}

function chooseBackup(name = 'jidou-backup.json') {
  const input = document.querySelector('input[type="file"][accept*="json"]') as HTMLInputElement
  const file = new File(['{}'], name, { type: 'application/json' })
  fireEvent.change(input, { target: { files: [file] } })
}

/** Submit the restore form. jsdom does not count a faked file selection as filling `required`, so a click on the button is blocked. */
function clickRestore() {
  const form = document.querySelector('input[type="file"][accept*="json"]')!.closest('form')!
  fireEvent.submit(form)
}

describe('Database Import', () => {
  test('Restore asks for confirmation, naming the file, and uploads nothing yet', async () => {
    renderTab()
    chooseBackup('jidou-backup.json')

    clickRestore()

    const dialog = await screen.findByRole('alertdialog', { name: 'Restore from backup?' })
    expect(dialog).toHaveTextContent('jidou-backup.json')
    expect(dialog).toHaveTextContent(/overwrite/i)
    expect(importRequests()).toHaveLength(0)
  })

  test('Cancel closes the dialog without uploading', async () => {
    renderTab()
    chooseBackup()
    clickRestore()

    fireEvent.click(await screen.findByRole('button', { name: 'Cancel' }))

    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    expect(importRequests()).toHaveLength(0)
  })

  test('confirming uploads the chosen file exactly once', async () => {
    renderTab()
    chooseBackup()
    clickRestore()

    fireEvent.click(await screen.findByRole('button', { name: 'Restore backup' }))

    await waitFor(() => expect(importRequests()).toHaveLength(1))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
  })
})

describe('Text import wording', () => {
  test('the full-mode description separates its sentences', () => {
    renderTab()
    expect(screen.getByText(/Each line should represent the full path of an episode file/)).toBeInTheDocument()
  })
})
