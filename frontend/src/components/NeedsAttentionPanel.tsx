import clsx from 'clsx'
import { Link } from 'react-router'
import { Card } from '@/components/ui/Card'
import { useIssues } from '@/hooks/useDashboard'
import { formatRelativeTime } from '@/utils/formatRelativeTime'
import { buildIssueRows, issuesCheckedAt, type IssueRow } from '@/utils/issueRows'

function IssueRowItem({ row }: { row: IssueRow }) {
  return (
    <li className="flex items-start gap-4 px-4 py-3">
      {/* Only the count is faded for the lowest-priority row: fading text and link too
          would drop them below readable contrast. */}
      <span
        className={clsx(
          'w-14 shrink-0 text-right text-2xl font-bold text-gray-900 dark:text-gray-100',
          row.dimmed && 'opacity-60',
        )}
      >
        {row.count}
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-gray-800 dark:text-gray-200">{row.label}</p>
        {row.detail && <p className="text-xs text-gray-500 dark:text-gray-400">{row.detail}</p>}
        {row.errors.map((error) => (
          <p key={error} className="text-xs text-[var(--color-ember-700)] dark:text-[var(--color-ember-300)] break-words">
            {error}
          </p>
        ))}
      </div>
      <Link
        to={row.to}
        className="shrink-0 text-sm font-medium text-[var(--color-ocean-600)] hover:underline dark:text-[var(--color-ocean-400)]"
      >
        {row.linkLabel}
      </Link>
    </li>
  )
}

/**
 * The Dashboard's "Needs attention" panel. Renders nothing while loading or when every
 * issue kind is switched off in Settings; a failed check shows a retry line and is never
 * presented as "All clear".
 */
export function NeedsAttentionPanel() {
  const { status, data, refetch } = useIssues()

  if (status === 'pending') return null

  if (status === 'error') {
    return (
      <p className="flex items-center gap-3 text-sm text-gray-500 dark:text-gray-400">
        <span>Couldn&apos;t check for issues</span>
        <button
          type="button"
          onClick={() => void refetch()}
          className="font-medium text-[var(--color-ocean-600)] hover:underline dark:text-[var(--color-ocean-400)]"
        >
          Retry
        </button>
      </p>
    )
  }

  const rows = buildIssueRows(data)
  if (rows.length === 0) {
    if (Object.values(data).every((kind) => kind == null)) return null
    const checkedAt = issuesCheckedAt(data)
    const ranAgo = checkedAt ? formatRelativeTime(checkedAt) : ''
    return (
      <p className="text-sm text-gray-500 dark:text-gray-400">
        <span className="font-medium text-gray-700 dark:text-gray-300">All clear</span>
        {ranAgo && <span> · Internal checks last ran {ranAgo}</span>}
      </p>
    )
  }

  return (
    <Card as="section">
      <div className="flex items-center justify-between rounded-t-lg border-b border-[var(--color-ember-200)] bg-[var(--color-ember-50)] px-4 py-2 dark:border-[var(--color-ember-800)] dark:bg-[var(--color-ember-900)]/30">
        <h2 className="text-sm font-semibold text-[var(--color-ember-700)] dark:text-[var(--color-ember-300)]">Needs attention</h2>
        <span className="text-xs text-[var(--color-ember-700)] dark:text-[var(--color-ember-300)]">
          {rows.length} {rows.length === 1 ? 'issue' : 'issues'}
        </span>
      </div>
      <ul className="divide-y divide-gray-100 dark:divide-gray-800">
        {rows.map((row) => (
          <IssueRowItem key={row.kind} row={row} />
        ))}
      </ul>
    </Card>
  )
}
