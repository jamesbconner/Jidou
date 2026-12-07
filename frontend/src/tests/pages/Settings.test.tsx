import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router'
import { describe, test, expect, vi, beforeEach, afterEach } from 'vitest'
import { createElement } from 'react'
import Settings from '@/pages/Settings'
import type { AppConfig, AppSettings, CacheStats, HealthCheck } from '@/types/api'

function makeConfig(overrides: Partial<AppConfig> = {}): AppConfig {
  return {
    today: '2026-08-21',
    app_name: 'Jidou',
    debug: false,
    database_url: 'postgresql://localhost/jidou',
    redis_url: 'redis://localhost:6379/0',
    tmdb_api_key_set: true,
    tmdb_base_url: 'https://api.themoviedb.org/3',
    tmdb_rate_limit_per_second: 0.5,
    tmdb_cache_ttl: 604_800,
    sftp_host: 'sftp.example.com',
    sftp_port: 22,
    sftp_username: 'jidou',
    sftp_remote_paths: '/',
    sftp_noscan_paths: '',
    llm_provider: 'none',
    llm_model: '',
    llm_base_url: null,
    llm_cache_ttl: 3600,
    media_paths: {
      tv: { container: '/data/media/tv', host: '/data/media/tv' },
      anime: { container: '/data/media/anime', host: '/data/media/anime' },
      movie: { container: '/data/media/movies', host: '/data/media/movies' },
    },
    image_cache_backend: 'disk',
    image_cache_host_path: '/data/image-cache',
    image_cache_expiration_enabled: true,
    image_cache_retention_days: 180,
    rss_config_path_set: false,
    api_key_enabled: false,
    sync_schedule_enabled: true,
    sync_schedule_hours: '3',
    rss_import_schedule_enabled: false,
    rss_import_schedule_hours: '',
    ...overrides,
  }
}

function makeAppSettings(overrides: Partial<AppSettings> = {}): AppSettings {
  return {
    show_adult_content: false,
    calendar_enabled: true,
    discover_enabled: true,
    dashboard_page_enabled: true,
    recent_episodes_enabled: true,
    recent_movies_enabled: true,
    recent_episodes_prefer_posters: false,
    similar_titles_enabled: true,
    similar_titles_count: 12,
    similar_titles_include_external: true,
    metadata_refresh_schedule_enabled: true,
    metadata_refresh_schedule_hours: '4',
    metadata_refresh_limit_per_run: 10,
    issues_files_enabled: true,
    issues_shows_enabled: true,
    issues_missing_episodes_enabled: true,
    issues_orphans_enabled: true,
    issues_failed_tasks_enabled: true,
    issues_services_enabled: true,
    issues_schedules_enabled: false,
    ...overrides,
  }
}

function makeCacheStats(overrides: Partial<CacheStats> = {}): CacheStats {
  return { count: 0, maxsize: 100, ttl_seconds: 86400, entries: [], ...overrides }
}

function makeHealth(overrides: Partial<HealthCheck> = {}): HealthCheck {
  return {
    healthy: true,
    version: '0.1.3',
    services: {
      database: { ok: true, latency_ms: 4.2, alembic_version: 'abc123def456' },
      redis: { ok: true, latency_ms: 1.1 },
      celery: { ok: true, latency_ms: 12.5, workers: ['worker1@host'] },
      tmdb: { ok: true, configured: true },
      sftp: { ok: true, configured: true },
      llm: { ok: true, configured: false },
    },
    ...overrides,
  }
}

function makeWrapper(entry = '/settings') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return ({ children }: { children: React.ReactNode }) =>
    createElement(
      QueryClientProvider,
      { client: qc },
      createElement(MemoryRouter, { initialEntries: [entry] }, children),
    )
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

function mockResponse(body: unknown = null, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: '',
    json: async () => body,
  } as Response
}

function setupFetch(options: {
  config?: AppConfig
  appSettings?: AppSettings
  cache?: CacheStats
  health?: HealthCheck
} = {}) {
  const config = options.config ?? makeConfig()
  const appSettings = options.appSettings ?? makeAppSettings()
  const cache = options.cache ?? makeCacheStats()
  const health = options.health ?? makeHealth()

  vi.mocked(fetch).mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method ?? 'GET'

    if (url.endsWith('/api/config')) return mockResponse(config)
    if (url.endsWith('/api/settings')) {
      if (method === 'PATCH') {
        const patch = init?.body ? JSON.parse(String(init.body)) : {}
        return mockResponse({ ...appSettings, ...patch })
      }
      return mockResponse(appSettings)
    }
    if (url.endsWith('/api/admin/cache')) return mockResponse(cache)
    if (url.endsWith('/api/admin/health')) return mockResponse(health)
    if (method === 'POST' && url.endsWith('/api/config/test/tmdb')) {
      return mockResponse({ ok: true, message: '120ms round trip' })
    }
    if (method === 'POST' && url.endsWith('/api/config/test/sftp')) {
      return mockResponse({ ok: true, message: '80ms round trip' })
    }
    if (method === 'POST' && url.endsWith('/api/config/test/redis')) {
      return mockResponse({ ok: true, message: '5ms round trip' })
    }
    return mockResponse(null)
  })
}

// The Services and TMDB Cache cards each have their own "Refresh" button;
// scope to the Services card specifically to avoid ambiguous matches.
function servicesRefreshButton(): HTMLElement {
  const heading = screen.getByRole('heading', { name: 'Services' })
  const card = heading.closest('.card') as HTMLElement
  return within(card).getByRole('button', { name: /refresh/i })
}

describe('Settings page — Services panel', () => {
  test('Database row shows a dash indicator and no detail before Refresh is clicked', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Services' }))

    await waitFor(() => expect(screen.getByText('Database')).toBeInTheDocument())
    expect(screen.getByText('Click Refresh to check service health')).toBeInTheDocument()
  })

  test('clicking Refresh surfaces the alembic revision on the Database row', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Services' }))

    await waitFor(() => expect(screen.getByText('Database')).toBeInTheDocument())
    fireEvent.click(servicesRefreshButton())

    await waitFor(() => {
      expect(screen.getByText('4.2 ms · rev abc123def456')).toBeInTheDocument()
    })
    expect(screen.queryByText('Click Refresh to check service health')).not.toBeInTheDocument()
  })

  test('Services card shows the running app version from the health check', async () => {
    setupFetch({ health: makeHealth({ version: '9.8.7' }) })
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Services' }))

    await waitFor(() => expect(screen.getByText('Database')).toBeInTheDocument())
    fireEvent.click(servicesRefreshButton())

    await waitFor(() => {
      expect(screen.getByTestId('app-version')).toHaveTextContent('v9.8.7')
    })
  })

  test('Database row omits the revision suffix when alembic_version is null', async () => {
    setupFetch({
      health: makeHealth({
        services: {
          ...makeHealth().services,
          database: { ok: true, latency_ms: 4.2, alembic_version: null },
        },
      }),
    })
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Services' }))

    await waitFor(() => expect(screen.getByText('Database')).toBeInTheDocument())
    fireEvent.click(servicesRefreshButton())

    await waitFor(() => {
      expect(screen.getByText('4.2 ms')).toBeInTheDocument()
    })
    expect(screen.queryByText(/rev /)).not.toBeInTheDocument()
  })

  test('overall Degraded badge and per-service failure surface when the database check fails', async () => {
    setupFetch({
      health: makeHealth({
        healthy: false,
        services: {
          ...makeHealth().services,
          database: { ok: false, latency_ms: 3.0, error: 'connection refused' },
        },
      }),
    })
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Services' }))

    await waitFor(() => expect(screen.getByText('Database')).toBeInTheDocument())
    fireEvent.click(servicesRefreshButton())

    await waitFor(() => {
      expect(screen.getByText('● Degraded')).toBeInTheDocument()
    })
    expect(screen.getByText('connection refused')).toBeInTheDocument()
  })

  test('TMDB Test button runs an on-demand connection test independent of the health refresh', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Services' }))

    await waitFor(() => expect(screen.getByText('TMDB')).toBeInTheDocument())
    const testButtons = screen.getAllByRole('button', { name: 'Test' })
    fireEvent.click(testButtons[0])

    await waitFor(() => {
      expect(screen.getByText('OK')).toBeInTheDocument()
    })
  })
})

describe('Settings page — tabs', () => {
  test('Data tab renders the import/export sections', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Data' }))

    expect(screen.getByText('Text File Import')).toBeInTheDocument()
    expect(screen.getByText('Database Export')).toBeInTheDocument()
    expect(screen.getByText('Database Import')).toBeInTheDocument()
  })

  test('Features tab renders the Show Detail, Dashboard, and Optional Pages cards', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Features' }))

    expect(screen.getByRole('heading', { name: 'Show Detail' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Dashboard' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Optional Pages' })).toBeInTheDocument()
  })

  test('General tab renders discrete config cards, including Media Paths and Image Cache', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())

    expect(screen.getByText('Database')).toBeInTheDocument()
    expect(screen.getByText('Redis')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'TMDB' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'LLM' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'SFTP' })).toBeInTheDocument()
    expect(screen.getByText('Media Paths')).toBeInTheDocument()
    expect(screen.getByText('Image Cache')).toBeInTheDocument()

    expect(screen.getByText('/data/media/tv')).toBeInTheDocument()
    expect(screen.getByText('/data/image-cache')).toBeInTheDocument()
    expect(screen.getByText('Enabled — 180d retention')).toBeInTheDocument()
  })

  test('Services tab renders the Services, TMDB Cache, and Schedules cards', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Services' }))

    expect(screen.getByRole('heading', { name: 'Services' })).toBeInTheDocument()
    expect(screen.getByText('TMDB Cache')).toBeInTheDocument()
    expect(screen.getByText('Schedules')).toBeInTheDocument()
  })
})

describe('Settings page — Show Detail panel (Similar Titles)', () => {
  test('reflects current similar-titles settings', async () => {
    setupFetch({
      appSettings: makeAppSettings({
        similar_titles_enabled: true,
        similar_titles_count: 20,
        similar_titles_include_external: false,
      }),
    })
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Features' }))

    await waitFor(() => expect(screen.getByRole('heading', { name: 'Show Detail' })).toBeInTheDocument())

    await waitFor(() =>
      expect(
        screen.getByRole('switch', { name: /^include titles not in your library/i }),
      ).not.toBeChecked(),
    )
    expect(screen.getByRole('switch', { name: /^similar titles/i })).toBeChecked()
    expect(screen.getByRole('spinbutton', { name: /number of titles to show/i })).toHaveValue(20)
  })

  test('turning the feature off PATCHes similar_titles_enabled=false', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Features' }))

    await waitFor(() => expect(screen.getByRole('heading', { name: 'Show Detail' })).toBeInTheDocument())
    await waitFor(() =>
      expect(screen.getByRole('switch', { name: /^similar titles/i })).toBeEnabled(),
    )
    fireEvent.click(screen.getByRole('switch', { name: /^similar titles/i }))

    await waitFor(() => {
      const patch = vi
        .mocked(fetch)
        .mock.calls.find(
          ([u, i]) => String(u).endsWith('/api/settings') && i?.method === 'PATCH',
        )
      expect(patch).toBeTruthy()
      expect(JSON.parse(String(patch![1]!.body))).toEqual({ similar_titles_enabled: false })
    })
  })

  test('editing the count PATCHes a clamped similar_titles_count', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Features' }))

    await waitFor(() => expect(screen.getByRole('heading', { name: 'Show Detail' })).toBeInTheDocument())
    await waitFor(() =>
      expect(
        screen.getByRole('spinbutton', { name: /number of titles to show/i }),
      ).toBeEnabled(),
    )
    fireEvent.change(screen.getByRole('spinbutton', { name: /number of titles to show/i }), {
      target: { value: '999' },
    })

    await waitFor(() => {
      const patch = vi
        .mocked(fetch)
        .mock.calls.find(
          ([u, i]) => String(u).endsWith('/api/settings') && i?.method === 'PATCH',
        )
      expect(patch).toBeTruthy()
      expect(JSON.parse(String(patch![1]!.body))).toEqual({ similar_titles_count: 40 })
    })
  })
})

describe('Settings page — Optional Pages panel', () => {
  test('turning off the Dashboard switch PATCHes dashboard_page_enabled=false', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Features' }))

    await waitFor(() =>
      expect(screen.getByRole('heading', { name: 'Optional Pages' })).toBeInTheDocument(),
    )
    await waitFor(() =>
      expect(screen.getByRole('switch', { name: /^dashboard/i })).toBeChecked(),
    )
    fireEvent.click(screen.getByRole('switch', { name: /^dashboard/i }))

    await waitFor(() => {
      const patch = vi
        .mocked(fetch)
        .mock.calls.find(
          ([u, i]) => String(u).endsWith('/api/settings') && i?.method === 'PATCH',
        )
      expect(patch).toBeTruthy()
      expect(JSON.parse(String(patch![1]!.body))).toEqual({ dashboard_page_enabled: false })
    })
  })
})

describe('Settings page — Appearance (banner style)', () => {
  afterEach(() => {
    try {
      localStorage.clear()
    } catch {
      /* jsdom localStorage always available; guard anyway */
    }
  })

  test('defaults to "Hero" when nothing is stored', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Features' }))

    const group = await screen.findByRole('radiogroup', { name: 'Show detail banner style' })
    expect(within(group).getByRole('radio', { name: 'Hero' })).toHaveAttribute(
      'aria-checked',
      'true',
    )
  })

  test('reflects a value already saved in localStorage', async () => {
    localStorage.setItem('jidou.bannerStyle', JSON.stringify('full'))
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Features' }))

    const group = await screen.findByRole('radiogroup', { name: 'Show detail banner style' })
    expect(within(group).getByRole('radio', { name: 'Full' })).toHaveAttribute(
      'aria-checked',
      'true',
    )
  })

  test('selecting a style writes localStorage and makes no /api/settings call', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper() })

    await waitFor(() => expect(screen.getByText('Application')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Features' }))

    const group = await screen.findByRole('radiogroup', { name: 'Show detail banner style' })
    fireEvent.click(within(group).getByRole('radio', { name: 'None' }))

    expect(localStorage.getItem('jidou.bannerStyle')).toBe(JSON.stringify('none'))
    const patchedSettings = vi
      .mocked(fetch)
      .mock.calls.some(
        ([u, i]) => String(u).endsWith('/api/settings') && i?.method === 'PATCH',
      )
    expect(patchedSettings).toBe(false)
  })
})

describe('Settings page: opens on ?tab=', () => {
  test('?tab=services opens Services', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper('/settings?tab=services') })
    expect(await screen.findByText('Click Refresh to check service health')).toBeInTheDocument()
  })

  test('?tab=features opens Features', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper('/settings?tab=features') })
    expect(await screen.findByText('Recently added movies')).toBeInTheDocument()
  })

  test('?tab=data opens Data', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper('/settings?tab=data') })
    expect(await screen.findByRole('heading', { name: 'Database Import' })).toBeInTheDocument()
  })

  test.each(['/settings', '/settings?tab=bogus', '/settings?tab=Services'])('%s opens General', async (entry) => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper(entry) })
    expect(await screen.findByText('Application')).toBeInTheDocument()
    expect(screen.queryByText('Click Refresh to check service health')).not.toBeInTheDocument()
  })

  test('other tabs can still be opened afterwards', async () => {
    setupFetch()
    render(createElement(Settings), { wrapper: makeWrapper('/settings?tab=services') })
    await screen.findByText('Click Refresh to check service health')

    fireEvent.click(screen.getByRole('button', { name: 'General' }))

    expect(await screen.findByText('Application')).toBeInTheDocument()
  })
})
