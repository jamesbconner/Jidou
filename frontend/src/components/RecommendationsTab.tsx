import { useState } from 'react'
import { Link } from 'react-router'
import {
  useRssRecommendations,
  useAcceptRssRecommendation,
  useBulkPatchRssSubscriptions,
  useSyncRssRecommendationShows,
} from '@/hooks/useRss'
import { Badge } from '@/components/ui/Badge'
import { Button } from '@/components/ui/Button'
import type { RssSubscriptionRecommendation } from '@/types/api'

export function RecommendationsTab() {
  const { data: recs = [], isLoading, refetch } = useRssRecommendations()
  const accept = useAcceptRssRecommendation()
  const bulkPatch = useBulkPatchRssSubscriptions()
  const sync = useSyncRssRecommendationShows()
  const [bypassCache, setBypassCache] = useState(false)
  const [filter, setFilter] = useState<'all' | 'activate' | 'deactivate'>('all')

  const visible = recs.filter((r) => filter === 'all' || r.recommendation === filter)
  const deactivateCount = recs.filter((r) => r.recommendation === 'deactivate').length
  const activateCount = recs.filter((r) => r.recommendation === 'activate').length

  const handleAcceptAll = () => {
    const items = visible.map((r) => ({ id: r.id, active: r.recommendation === 'activate' }))
    bulkPatch.mutate(items)
  }

  const handleAcceptOne = (rec: RssSubscriptionRecommendation) => {
    accept.mutate({ id: rec.id, update: { active: rec.recommendation === 'activate' } })
  }

  if (isLoading) return <p className="text-sm text-gray-400 dark:text-gray-500 py-6">Loading recommendations…</p>

  return (
    <section className="space-y-4">
      {/* Summary + controls */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex gap-2">
          {(['all', 'deactivate', 'activate'] as const).map((f) => {
            const label =
              f === 'all'
                ? `All (${recs.length})`
                : f === 'deactivate'
                ? `Deactivate (${deactivateCount})`
                : `Activate (${activateCount})`
            return (
              <button
                key={f}
                onClick={() => setFilter(f)}
                className={`px-3 py-1 text-xs rounded-full border font-medium transition-colors ${
                  filter === f
                    ? f === 'deactivate'
                      ? 'bg-amber-100 border-amber-400 text-amber-800 dark:bg-amber-950/40 dark:border-amber-700 dark:text-amber-300'
                      : f === 'activate'
                      ? 'bg-green-100 border-green-400 text-green-800 dark:bg-green-950/40 dark:border-green-700 dark:text-green-300'
                      : 'bg-[var(--color-ocean-100)] border-[var(--color-ocean-400)] text-[var(--color-ocean-800)] dark:bg-[var(--color-ocean-950)]/40 dark:border-[var(--color-ocean-700)] dark:text-[var(--color-ocean-300)]'
                    : 'border-gray-300 dark:border-gray-600 text-gray-500 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-500'
                }`}
              >
                {label}
              </button>
            )
          })}
        </div>
        <div className="ml-auto flex gap-2">
          <label
            className="flex items-center gap-1.5 text-xs text-gray-600 dark:text-gray-300"
            title="Fetch live from TMDB instead of using cached responses, which can be days old"
          >
            <input
              type="checkbox"
              checked={bypassCache}
              onChange={(e) => setBypassCache(e.target.checked)}
            />
            Bypass cache
          </label>
          <Button
            onClick={() => sync.mutate({ bypassCache })}
            disabled={sync.isPending}
            variant="secondary"
            tone="light"
            size="md"
            title="Re-fetch TMDB metadata for the shows behind these recommendations"
          >
            {sync.isPending ? 'Syncing…' : 'Sync shows'}
          </Button>
          <Button onClick={() => refetch()} variant="secondary" tone="light" size="md">
            Refresh
          </Button>
          <button
            onClick={handleAcceptAll}
            disabled={visible.length === 0 || bulkPatch.isPending}
            className="px-3 py-1.5 text-sm rounded bg-[var(--color-ocean-600)] text-white hover:bg-[var(--color-ocean-700)] dark:hover:bg-[var(--color-ocean-500)] disabled:opacity-50"
          >
            {bulkPatch.isPending ? 'Applying…' : `Accept all (${visible.length})`}
          </button>
        </div>
      </div>

      {sync.isSuccess && (
        <p role="status" className="text-xs text-gray-500 dark:text-gray-400">
          Synced {sync.data.shows_updated} of {sync.data.shows_checked} shows
          {sync.data.shows_failed > 0 && ` (${sync.data.shows_failed} failed — see logs)`}.
        </p>
      )}
      {sync.isError && (
        <p role="alert" className="text-xs text-red-600 dark:text-red-400">
          Could not sync shows from TMDB. Try again shortly.
        </p>
      )}

      {recs.length === 0 ? (
        <div className="border rounded-lg p-8 text-center text-gray-400 dark:text-gray-500 text-sm">
          No recommendations — all subscriptions match their show&apos;s current status.
        </div>
      ) : visible.length === 0 ? (
        <div className="border rounded-lg p-8 text-center text-gray-400 dark:text-gray-500 text-sm">
          No subscriptions match the current filter.
        </div>
      ) : (
        <div className="border rounded-lg overflow-hidden">
          <table className="w-full text-sm text-left">
            <thead className="bg-gray-50 dark:bg-gray-900 text-xs text-gray-500 dark:text-gray-400 uppercase">
              <tr>
                <th className="px-3 py-2">Subscription / Show</th>
                <th className="px-3 py-2 w-32">TMDB Status</th>
                <th className="px-3 py-2 w-24">Currently</th>
                <th className="px-3 py-2 w-32">Recommendation</th>
                <th className="px-3 py-2 w-24"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 dark:divide-gray-800">
              {visible.map((rec) => (
                <tr key={rec.id} className="hover:bg-gray-50 dark:hover:bg-gray-900">
                  <td className="px-3 py-2">
                    <p className="font-medium text-gray-900 dark:text-gray-100">{rec.name}</p>
                    {rec.show && (
                      <Link
                        to={`/shows/${rec.show.id}`}
                        className="text-xs text-[var(--color-ocean-500)] dark:text-[var(--color-ocean-400)] hover:underline"
                      >
                        {rec.show.title} ↗
                      </Link>
                    )}
                  </td>
                  <td className="px-3 py-2 text-xs text-gray-600 dark:text-gray-300">
                    {rec.show?.status ?? '—'}
                  </td>
                  <td className="px-3 py-2">
                    {rec.active
                      ? <Badge color="bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300">active</Badge>
                      : <Badge color="bg-gray-100 text-gray-500 dark:bg-gray-800 dark:text-gray-400">inactive</Badge>}
                  </td>
                  <td className="px-3 py-2">
                    {rec.recommendation === 'deactivate'
                      ? <Badge color="bg-amber-100 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300">Deactivate</Badge>
                      : <Badge color="bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300">Activate</Badge>}
                  </td>
                  <td className="px-3 py-2">
                    <button
                      onClick={() => handleAcceptOne(rec)}
                      disabled={accept.isPending || bulkPatch.isPending}
                      className="text-xs text-[var(--color-ocean-600)] dark:text-[var(--color-ocean-400)] hover:underline disabled:opacity-50"
                    >
                      Accept
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
