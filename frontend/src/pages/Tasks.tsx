import { useState } from 'react'
import { useTasks, useTaskCount, useActiveTasks, useTask, useTaskDetail, useTaskDetailCache, useTriggerTask, useCancelTask, useDeleteTask } from '@/hooks/useTasks'
import { useTaskProgress } from '@/hooks/useTaskProgress'
import { useInitialUrlChoice } from '@/hooks/useInitialUrlChoice'
import { TaskProgressBar } from '@/components/TaskProgressBar'
import { TaskEventLog } from '@/components/TaskEventLog'
import { Pagination } from '@/components/Pagination'
import { Button } from '@/components/ui/Button'
import { Card } from '@/components/ui/Card'
import type { TaskList, TaskStatus, TaskType } from '@/types/api'
import { taskTypeLabel } from '@/utils/taskTypeLabel'

function LiveTask({ taskId }: { taskId: number }) {
  const { data: task } = useTask(taskId)
  useTaskProgress(task?.celery_task_id ?? null, taskId)
  return null
}

function TaskLogPanel({ task }: { task: TaskList }) {
  const [open, setOpen] = useState(false)
  // useTaskDetail fetches on open and merges the response with any live WS
  // events already in the cache, preventing stale HTTP responses from
  // overwriting events that arrived during the network round-trip.
  const { data: detail } = useTaskDetail(open ? task.id : 0)
  // Subscribe to the cache without fetching so the count badge stays accurate
  // while the panel is closed (populated by LiveTask for active tasks, or
  // after the first time the panel is opened for completed tasks).
  const { data: cached } = useTaskDetailCache(task.id)

  const isLive = task.status === 'pending' || task.status === 'running'
  const events = detail?.event_log ?? cached?.event_log ?? []

  return (
    <div className="mt-2">
      <button
        onClick={() => setOpen((o) => !o)}
        className="text-xs text-[var(--color-ocean-600)] dark:text-[var(--color-ocean-400)] hover:underline"
      >
        {open ? 'Hide log' : `View log${events.length ? ` (${events.length})` : ''}`}
      </button>
      {open && (
        <div className="mt-2 bg-gray-50 dark:bg-gray-900 rounded p-2 border border-gray-100 dark:border-gray-800">
          <TaskEventLog events={events} live={isLive} />
        </div>
      )}
    </div>
  )
}

const TASK_DESCRIPTIONS: Record<TaskType, string> = {
  scan: 'Connects to the SFTP server and lists remote files. New files are recorded in the database with status DISCOVERED. No files are downloaded.',
  download: 'Downloads all DISCOVERED files from the SFTP server to the local staging directory.',
  match: 'Parses filenames of DOWNLOADED files using regex and (optionally) LLM, then matches them to shows and episodes in the database.',
  route: 'Moves all MATCHED files from the staging directory to their final media library path. Creates season subdirectories as needed.',
  sync: 'Runs the full pipeline in sequence: Scan → Download → Match → Route.',
  import: 'Imports episode file paths from a text file, matching them to shows and episodes via TMDB lookup.',
  db_import: 'Imports show and episode metadata from a structured CSV or database export.',
  rss_import: 'Downloads the remote YaRSS2 config and syncs feeds and subscriptions into the database.',
  rss_publish: 'Composes the Jidou database state into a YaRSS2 config and uploads it to the remote server.',
  seed: 'One-time baseline: marks all pre-existing SFTP files as SEEDED so they are never re-downloaded.',
  backfill_show_metadata: 'One-time maintenance: refetches full TMDB details for shows with no genre data and reapplies genres/external_ids/etc.',
  refresh_show_metadata: 'Refetches TMDB status, next/last episode and ratings for a capped batch of the stalest or most suspect shows. Runs on a schedule; user-managed fields are never changed.',
}

/** Every task status the filter offers, in lifecycle order. */
export const TASK_STATUSES: readonly TaskStatus[] = ['pending', 'running', 'completed', 'failed', 'cancelled']

const PAGE_SIZE_OPTIONS = [10, 20, 50, 100]
// 'seed' and 'backfill_show_metadata' are intentionally excluded — both are
// one-time maintenance operations triggered from Settings, not here.
const TYPE_OPTIONS: (TaskType | '')[] = ['', 'scan', 'download', 'match', 'route', 'sync', 'import', 'db_import', 'rss_import', 'rss_publish', 'refresh_show_metadata']

// Task types a user can start by hand; the rest are scheduled, one-time (Settings)
// or started from other pages.
const TRIGGER_OPTIONS: TaskType[] = ['scan', 'download', 'match', 'route', 'sync', 'refresh_show_metadata']

export default function Tasks() {
  const [taskType, setTaskType] = useState<TaskType>('sync')
  const [dryRun, setDryRun] = useState(false)

  const [filterType, setFilterType] = useState<TaskType | ''>('')
  // A `?status=` link (for example from the Dashboard) picks the starting status filter.
  const urlStatus = useInitialUrlChoice('status', TASK_STATUSES)
  const [filterStatus, setFilterStatus] = useState<TaskStatus | ''>(urlStatus ?? '')
  const [pageSize, setPageSize] = useState(20)
  const [maxRecords, setMaxRecords] = useState<number | null>(200)
  const [page, setPage] = useState(0)

  const offset = page * pageSize
  // Cap the fetched page at maxRecords total across all pages combined — the
  // last page under the cap is truncated rather than showing a full pageSize.
  const effectiveLimit = maxRecords !== null
    ? Math.max(0, Math.min(pageSize, maxRecords - offset))
    : pageSize
  const params = {
    limit: effectiveLimit,
    offset,
    taskType: filterType || undefined,
    status: filterStatus || undefined,
  }

  const { data: tasks = [], isLoading } = useTasks(params)
  const { data: countData } = useTaskCount(filterType || undefined, filterStatus || undefined)
  const total = countData?.total
  const effectiveTotal = total !== undefined
    ? (maxRecords !== null ? Math.min(total, maxRecords) : total)
    : undefined
  const totalPages = Math.max(1, Math.ceil((effectiveTotal ?? 1) / pageSize))

  // Clamp page when total shrinks (e.g. after cancel or refetch).
  // Self-correcting: once page is clamped, the condition is false on the
  // next render, so this converges without needing an effect.
  if (page >= totalPages) setPage(Math.max(0, totalPages - 1))

  const triggerTask = useTriggerTask()
  const cancelTask = useCancelTask()
  const deleteTask = useDeleteTask()

  const { data: activeTasks = [] } = useActiveTasks()

  function handleFilterChange(type: TaskType | '') {
    setFilterType(type)
    setPage(0)
  }

  function handleStatusChange(status: TaskStatus | '') {
    setFilterStatus(status)
    setPage(0)
  }

  function handlePageSizeChange(size: number) {
    setPageSize(size)
    setPage(0)
  }

  function handleMaxRecordsChange(val: string) {
    setMaxRecords(val === 'all' ? null : Number(val))
    setPage(0)
  }

  return (
    <div className="space-y-6">
      {activeTasks.map((t) => (
        <LiveTask key={t.id} taskId={t.id} />
      ))}

      <h1 className="text-2xl font-bold dark:text-gray-100">Tasks</h1>

      {/* Trigger panel */}
      <Card padding="md" className="space-y-3">
        <div className="flex items-end gap-4 flex-wrap">
          <div>
            <label className="text-xs text-gray-500 dark:text-gray-400 block mb-1">Task type</label>
            <select
              value={taskType}
              onChange={(e) => setTaskType(e.target.value as TaskType)}
              className="border rounded px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-gray-800 dark:text-gray-100"
            >
              {TRIGGER_OPTIONS.map((t) => (
                <option key={t} value={t}>{taskTypeLabel(t)}</option>
              ))}
            </select>
          </div>
          <label className="flex items-center gap-2 text-sm dark:text-gray-300">
            <input
              type="checkbox"
              checked={dryRun}
              onChange={(e) => setDryRun(e.target.checked)}
              className="rounded"
            />
            Dry run
          </label>
          <Button onClick={() => triggerTask.mutate({ task_type: taskType, dry_run: dryRun })} disabled={triggerTask.isPending} variant="primary" tone="light" size="md">
            Run
          </Button>
          {triggerTask.isError && (
            <p className="text-red-600 dark:text-red-400 text-xs">{(triggerTask.error as Error).message}</p>
          )}
        </div>
        <p className="text-xs text-gray-500 dark:text-gray-400">{TASK_DESCRIPTIONS[taskType]}</p>
      </Card>

      {/* List controls */}
      <div className="flex items-center gap-4 flex-wrap">
        <div>
          <label htmlFor="tasks-filter-type" className="text-xs text-gray-500 dark:text-gray-400 mr-2">Filter by type</label>
          <select
            id="tasks-filter-type"
            value={filterType}
            onChange={(e) => handleFilterChange(e.target.value as TaskType | '')}
            className="border rounded px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-gray-800 dark:text-gray-100"
          >
            {TYPE_OPTIONS.map((t) => (
              <option key={t} value={t}>{t ? taskTypeLabel(t) : 'All types'}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="tasks-filter-status" className="text-xs text-gray-500 dark:text-gray-400 mr-2">Filter by status</label>
          <select
            id="tasks-filter-status"
            value={filterStatus}
            onChange={(e) => handleStatusChange(e.target.value as TaskStatus | '')}
            className="border rounded px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-gray-800 dark:text-gray-100"
          >
            <option value="">All statuses</option>
            {TASK_STATUSES.map((st) => (
              <option key={st} value={st}>{st}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="tasks-page-size" className="text-xs text-gray-500 dark:text-gray-400 mr-2">Per page</label>
          <select
            id="tasks-page-size"
            value={pageSize}
            onChange={(e) => handlePageSizeChange(Number(e.target.value))}
            className="border rounded px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-gray-800 dark:text-gray-100"
          >
            {PAGE_SIZE_OPTIONS.map((n) => (
              <option key={n} value={n}>{n}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="tasks-max-records" className="text-xs text-gray-500 dark:text-gray-400 mr-2">Max records</label>
          <select
            id="tasks-max-records"
            value={maxRecords === null ? 'all' : String(maxRecords)}
            onChange={(e) => handleMaxRecordsChange(e.target.value)}
            className="border rounded px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 dark:bg-gray-800 dark:text-gray-100"
          >
            {[1, 5, 10, 25, 50, 100, 200, 500].map((n) => (
              <option key={n} value={n}>{n}</option>
            ))}
            <option value="all">All</option>
          </select>
        </div>
        <span className="text-xs text-gray-500 dark:text-gray-400 ml-auto">
          {total === undefined ? '—' : (
            maxRecords !== null && total > maxRecords
              ? `${maxRecords} of ${total} task${total !== 1 ? 's' : ''}`
              : `${total} task${total !== 1 ? 's' : ''}`
          )}
          {filterType ? ` · ${filterType}` : ''}
          {filterStatus ? ` · ${filterStatus}` : ''}
        </span>
      </div>

      {/* Task list */}
      {isLoading ? (
        <p className="text-gray-400 dark:text-gray-500 text-sm">Loading…</p>
      ) : tasks.length === 0 ? (
        <p className="text-gray-500 dark:text-gray-400 text-sm">No tasks found.</p>
      ) : (
        <div className="space-y-2">
          {tasks.map((t) => (
            <Card key={t.id} padding="md">
              <TaskProgressBar
                task={t}
                onCancel={
                  t.status === 'pending' || t.status === 'running'
                    ? () => cancelTask.mutate(t.id)
                    : undefined
                }
                onDelete={() => deleteTask.mutate(t.id)}
              />
              <p className="text-xs text-gray-400 dark:text-gray-500 mt-1">
                Started {new Date(t.created_at).toLocaleString()}
                {t.completed_at && ` · Finished ${new Date(t.completed_at).toLocaleString()}`}
              </p>
              <TaskLogPanel task={t} />
            </Card>
          ))}
        </div>
      )}

      {/* Pagination */}
      <div className="flex items-center justify-center">
        <Pagination page={page} totalPages={totalPages} onPageChange={setPage} />
      </div>
    </div>
  )
}
