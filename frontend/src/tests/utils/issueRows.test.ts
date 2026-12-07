import { describe, test, expect } from 'vitest'
import { buildIssueRows, issuesCheckedAt } from '@/utils/issueRows'
import type { AdminIssues } from '@/types/api'

const NOW = Date.parse('2026-12-06T12:00:00Z')
const ago = (ms: number) => new Date(NOW - ms).toISOString()
const MIN = 60_000

const FULL: AdminIssues = {
  files: { unmatched: 3, errored: 1 },
  shows: { total: 5, no_path: 2, no_content_type: 1, no_episodes: 4 },
  missing_episodes: { episodes: 12, shows: 2 },
  orphans: { records: 4 },
  failed_tasks: { count: 2, latest_type: 'refresh_show_metadata', latest_at: ago(5 * MIN) },
  services: {
    failing: [
      { name: 'redis', error: 'refused' },
      { name: 'celery', error: 'Skipped: Redis is unreachable' },
    ],
    checked_at: ago(MIN),
  },
  schedules: { off: ['sync', 'rss_import'] },
}

const NONE: AdminIssues = {
  files: null,
  shows: null,
  missing_episodes: null,
  orphans: null,
  failed_tasks: null,
  services: null,
  schedules: null,
}

const rows = (issues: Partial<AdminIssues>) => buildIssueRows({ ...NONE, ...issues }, NOW)

describe('buildIssueRows', () => {
  test('fixed order, counts, links and link labels', () => {
    const got = buildIssueRows(FULL, NOW).map((r) => [r.kind, r.count, r.to, r.linkLabel])
    expect(got).toEqual([
      ['files', 4, '/files?status=unmatched', 'Resolve in Files'],
      ['shows', 5, '/shows?tab=data', 'Resolve in Shows'],
      ['missing_episodes', 12, '/shows?tab=missing', 'Resolve in Shows'],
      ['orphans', 4, '/shows?tab=data', 'Resolve in Shows'],
      ['failed_tasks', 2, '/tasks?status=failed', 'Resolve in Tasks'],
      ['services', 2, '/settings?tab=services', 'Check in Services'],
      ['schedules', 2, '/settings?tab=services', 'Resolve in Settings'],
    ])
  })

  test('labels', () => {
    expect(buildIssueRows(FULL, NOW).map((r) => r.label)).toEqual([
      'files unmatched or errored',
      'shows missing a path, type or episodes',
      'aired episodes with no file',
      'orphaned tracking records',
      'tasks failed in the last 7 days',
      'services failing',
      'schedules switched off',
    ])
  })

  test('labels are singular for a count of one', () => {
    const got = rows({
      files: { unmatched: 1, errored: 0 },
      shows: { total: 1, no_path: 1, no_content_type: 0, no_episodes: 0 },
      missing_episodes: { episodes: 1, shows: 1 },
      orphans: { records: 1 },
      failed_tasks: { count: 1, latest_type: null, latest_at: null },
      services: { failing: [{ name: 'redis', error: null }], checked_at: ago(MIN) },
      schedules: { off: ['sync'] },
    })
    expect(got.map((r) => r.label)).toEqual([
      'file unmatched or errored',
      'show missing a path, type or episodes',
      'aired episode with no file',
      'orphaned tracking record',
      'task failed in the last 7 days',
      'service failing',
      'schedule switched off',
    ])
  })

  test('details', () => {
    const d = Object.fromEntries(buildIssueRows(FULL, NOW).map((r) => [r.kind, r.detail]))
    expect(d).toEqual({
      files: '3 unmatched · 1 errored',
      shows: '2 no path · 1 no type · 4 no episodes',
      missing_episodes: 'across 2 shows',
      orphans: '',
      failed_tasks: 'most recent: Refresh Show Metadata, 5 min ago',
      services: 'redis, celery · checked 1 min ago',
      schedules: 'Sync, RSS import',
    })
  })

  test('missing episodes detail is singular for one show', () => {
    expect(rows({ missing_episodes: { episodes: 3, shows: 1 } })[0].detail).toBe('across 1 show')
  })

  test('files detail omits a zero half and the link follows the counts', () => {
    const onlyErrors = rows({ files: { unmatched: 0, errored: 2 } })[0]
    expect(onlyErrors.detail).toBe('2 errored')
    expect(onlyErrors.to).toBe('/files?status=error')
    const onlyUnmatched = rows({ files: { unmatched: 2, errored: 0 } })[0]
    expect(onlyUnmatched.detail).toBe('2 unmatched')
    expect(onlyUnmatched.to).toBe('/files?status=unmatched')
  })

  test('shows detail lists only the non-zero causes', () => {
    const got = rows({ shows: { total: 1, no_path: 0, no_content_type: 1, no_episodes: 0 } })[0]
    expect(got.detail).toBe('1 no type')
  })

  test('failed task detail drops null or unparseable parts, never undefined or NaN', () => {
    const detail = (latest_type: string | null, latest_at: string | null) =>
      rows({ failed_tasks: { count: 1, latest_type, latest_at } })[0].detail
    expect(detail(null, null)).toBe('')
    expect(detail('sync', null)).toBe('most recent: Sync')
    expect(detail(null, ago(2 * MIN))).toBe('most recent: 2 min ago')
    expect(detail('sync', 'garbage')).toBe('most recent: Sync')
  })

  test('services errors, including a failure without an error text', () => {
    const got = rows({
      services: {
        failing: [
          { name: 'redis', error: 'refused' },
          { name: 'database', error: null },
        ],
        checked_at: 'garbage',
      },
    })[0]
    expect(got.errors).toEqual(['redis: refused', 'database'])
    expect(got.detail).toBe('redis, database')
  })

  test('rows other than services have no errors', () => {
    expect(buildIssueRows(FULL, NOW).filter((r) => r.kind !== 'services').every((r) => r.errors.length === 0)).toBe(true)
  })

  test('only the schedules row is dimmed', () => {
    expect(buildIssueRows(FULL, NOW).filter((r) => r.dimmed).map((r) => r.kind)).toEqual(['schedules'])
  })

  test('zero counts and switched-off kinds add no row', () => {
    expect(
      rows({
        files: { unmatched: 0, errored: 0 },
        shows: { total: 0, no_path: 0, no_content_type: 0, no_episodes: 0 },
        missing_episodes: { episodes: 0, shows: 0 },
        orphans: { records: 0 },
        failed_tasks: { count: 0, latest_type: null, latest_at: null },
        services: { failing: [], checked_at: ago(MIN) },
        schedules: { off: [] },
      }),
    ).toEqual([])
    expect(buildIssueRows(NONE, NOW)).toEqual([])
  })
})

describe('issuesCheckedAt', () => {
  test('returns services.checked_at, or null when services is off', () => {
    expect(issuesCheckedAt(FULL)).toBe(FULL.services?.checked_at)
    expect(issuesCheckedAt(NONE)).toBeNull()
  })
})
