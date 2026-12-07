import type { AdminIssues } from '@/types/api'
import { formatRelativeTime } from '@/utils/formatRelativeTime'
import { taskTypeLabel } from '@/utils/taskTypeLabel'

export type IssueKind =
  | 'files'
  | 'shows'
  | 'missing_episodes'
  | 'orphans'
  | 'failed_tasks'
  | 'services'
  | 'schedules'

export interface IssueRow {
  kind: IssueKind
  /** The large number on the row. */
  count: number
  /** What the count counts, e.g. "files unmatched or errored". */
  label: string
  /** One line of extra detail; empty when there is nothing to add. */
  detail: string
  /** Services row only: one "<name>: <error>" entry per failing check. */
  errors: string[]
  linkLabel: string
  to: string
  /** Lowest-priority row, drawn muted. */
  dimmed: boolean
}

const SCHEDULE_NAMES: Record<string, string> = {
  sync: 'Sync',
  rss_import: 'RSS import',
  metadata_refresh: 'Metadata refresh',
}

const plural = (n: number, one: string, many: string) => (n === 1 ? one : many)
const join = (parts: (string | false | null | undefined)[], sep: string) =>
  parts.filter(Boolean).join(sep)

type Base = Pick<IssueRow, 'kind' | 'count' | 'label' | 'linkLabel' | 'to'> &
  Partial<Pick<IssueRow, 'detail' | 'errors' | 'dimmed'>>

function row(base: Base): IssueRow | null {
  if (base.count <= 0) return null
  return { detail: '', errors: [], dimmed: false, ...base }
}

type Builder = (issues: AdminIssues, now: number) => IssueRow | null | undefined

const BUILDERS: Builder[] = [
  ({ files }) => {
    if (!files) return null
    const count = files.unmatched + files.errored
    return row({
      kind: 'files',
      count,
      label: `${plural(count, 'file', 'files')} unmatched or errored`,
      detail: join(
        [files.unmatched > 0 && `${files.unmatched} unmatched`, files.errored > 0 && `${files.errored} errored`],
        ' · ',
      ),
      linkLabel: 'Resolve in Files',
      to: files.unmatched > 0 ? '/files?status=unmatched' : '/files?status=error',
    })
  },
  ({ shows }) =>
    shows &&
    row({
      kind: 'shows',
      count: shows.total,
      label: `${plural(shows.total, 'show', 'shows')} missing a path, type or episodes`,
      detail: join(
        [
          shows.no_path > 0 && `${shows.no_path} no path`,
          shows.no_content_type > 0 && `${shows.no_content_type} no type`,
          shows.no_episodes > 0 && `${shows.no_episodes} no episodes`,
        ],
        ' · ',
      ),
      linkLabel: 'Resolve in Shows',
      to: '/shows?tab=data',
    }),
  ({ missing_episodes: m }) =>
    m &&
    row({
      kind: 'missing_episodes',
      count: m.episodes,
      label: `aired ${plural(m.episodes, 'episode', 'episodes')} with no file`,
      detail: `across ${m.shows} ${plural(m.shows, 'show', 'shows')}`,
      linkLabel: 'Resolve in Shows',
      to: '/shows?tab=missing',
    }),
  ({ orphans }) =>
    orphans &&
    row({
      kind: 'orphans',
      count: orphans.records,
      label: `orphaned tracking ${plural(orphans.records, 'record', 'records')}`,
      linkLabel: 'Resolve in Shows',
      to: '/shows?tab=data',
    }),
  ({ failed_tasks: f }, now) => {
    if (!f) return null
    const type = f.latest_type ? taskTypeLabel(f.latest_type) : ''
    const when = f.latest_at ? formatRelativeTime(f.latest_at, now) : ''
    const recent = join([type, when], ', ')
    return row({
      kind: 'failed_tasks',
      count: f.count,
      label: `${plural(f.count, 'task', 'tasks')} failed in the last 7 days`,
      detail: recent && `most recent: ${recent}`,
      linkLabel: 'Resolve in Tasks',
      to: '/tasks?status=failed',
    })
  },
  ({ services }, now) => {
    if (!services) return null
    const checked = formatRelativeTime(services.checked_at, now)
    return row({
      kind: 'services',
      count: services.failing.length,
      label: `${plural(services.failing.length, 'service', 'services')} failing`,
      detail: join([services.failing.map((f) => f.name).join(', '), checked && `checked ${checked}`], ' · '),
      errors: services.failing.map((f) => (f.error ? `${f.name}: ${f.error}` : f.name)),
      linkLabel: 'Check in Services',
      to: '/settings?tab=services',
    })
  },
  ({ schedules }) =>
    schedules &&
    row({
      kind: 'schedules',
      count: schedules.off.length,
      label: `${plural(schedules.off.length, 'schedule', 'schedules')} switched off`,
      detail: schedules.off.map((s) => SCHEDULE_NAMES[s] ?? s).join(', '),
      linkLabel: 'Resolve in Settings',
      to: '/settings?tab=services',
      dimmed: true,
    }),
]

/**
 * Display rows for the Needs attention panel, in the fixed kind order. Kinds that are
 * switched off (`null`) or have a zero count produce no row.
 */
export function buildIssueRows(issues: AdminIssues, now: number = Date.now()): IssueRow[] {
  return BUILDERS.map((build) => build(issues, now)).filter((r): r is IssueRow => Boolean(r))
}

/** When the cached internal checks last ran, or `null` when the services kind is switched off. */
export function issuesCheckedAt(issues: AdminIssues): string | null {
  return issues.services?.checked_at ?? null
}
