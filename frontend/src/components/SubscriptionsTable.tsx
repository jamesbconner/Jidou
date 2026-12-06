import { useState } from 'react'
import { Link } from 'react-router'
import { usePatchRssSubscription, useDeleteRssSubscription } from '@/hooks/useRss'
import { Badge } from '@/components/ui/Badge'
import { SubscriptionCreateModal } from '@/components/SubscriptionCreateModal'
import { SubscriptionEditModal } from '@/components/SubscriptionEditModal'
import { SubPreviewModal } from '@/components/SubPreviewModal'
import type { RssFeedRead, RssSubscriptionRead } from '@/types/api'

/**
 * Whether the downloader treats a subscription as live, as a clickable badge.
 *
 * @param active Jidou's active flag for the subscription.
 * @param published Whether the subscription already has a key in the server's config.
 * @param onToggle Flips the active flag.
 */
function DownloaderState({ active, published, onToggle }: { active: boolean; published: boolean; onToggle: () => void }) {
  const label = active ? (published ? 'live' : 'live after publish') : 'paused'
  const hint = active
    ? published
      ? 'The downloader treats this as live.'
      : 'It goes live in the downloader once published.'
    : 'The downloader skips this.'
  const action = active ? 'pause' : 'make live'
  return (
    <button
      onClick={onToggle}
      title={`${hint} Click to ${action}.`}
      aria-label={`${label} — click to ${action}`}
      aria-pressed={active}
    >
      <Badge
        color={
          active
            ? 'bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300 hover:ring-1 hover:ring-green-400'
            : 'bg-gray-100 text-gray-500 dark:bg-gray-800 dark:text-gray-400 hover:ring-1 hover:ring-gray-400'
        }
      >
        {label}
      </Badge>
    </button>
  )
}

export function SubscriptionsTable({ subs, feeds }: { subs: RssSubscriptionRead[]; feeds: RssFeedRead[] }) {
  const patch = usePatchRssSubscription()
  const del = useDeleteRssSubscription()
  const [editSub, setEditSub] = useState<RssSubscriptionRead | null>(null)
  const [previewSub, setPreviewSub] = useState<RssSubscriptionRead | null>(null)
  const [createOpen, setCreateOpen] = useState(false)

  return (
    <>
      {createOpen && <SubscriptionCreateModal feeds={feeds} onClose={() => setCreateOpen(false)} />}
      {editSub && <SubscriptionEditModal sub={editSub} feeds={feeds} onClose={() => setEditSub(null)} />}
      {previewSub && <SubPreviewModal sub={previewSub} onClose={() => setPreviewSub(null)} />}

      <div className="flex justify-end mb-2">
        <button
          onClick={() => setCreateOpen(true)}
          className="px-3 py-1.5 text-sm rounded bg-[var(--color-ocean-600)] text-white hover:bg-[var(--color-ocean-700)] dark:hover:bg-[var(--color-ocean-500)]"
        >
          + New Subscription
        </button>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm text-left">
          <thead className="bg-gray-50 dark:bg-gray-900 text-xs text-gray-500 dark:text-gray-400 uppercase">
            <tr>
              <th className="px-3 py-2 w-16">Key</th>
              <th className="px-3 py-2">Name / Show</th>
              <th className="px-3 py-2 w-20" title="Included in the published YaRSS2 config when you Publish.">In config</th>
              <th className="px-3 py-2 w-24" title="Whether the downloader treats this subscription as live. Jidou controls this flag. A subscription that is not published yet goes live once it is published.">Downloader</th>
              <th className="px-3 py-2 w-36"></th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-800">
            {subs.map((sub) => {
              const hasKey = sub.remote_key !== null
              // Not published and not going to be: nothing to run until it is put in the config.
              const notInConfig = !hasKey && !sub.enabled_in_config
              return (
                <tr key={sub.id} className="hover:bg-gray-50 dark:hover:bg-gray-900">
                  <td className="px-3 py-2 font-mono text-xs text-gray-500 dark:text-gray-400">
                    {sub.remote_key ?? (
                      <span
                        title={
                          sub.enabled_in_config
                            ? "Not in the server's config yet. Publish to give it a key."
                            : "Not in the server's config yet. Turn on In config, then Publish, to give it a key."
                        }
                      >
                        <Badge color="bg-yellow-100 text-yellow-700 dark:bg-yellow-950/40 dark:text-yellow-300">not published</Badge>
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <button
                      onClick={() => setEditSub(sub)}
                      className="font-medium text-left text-gray-900 dark:text-gray-100 hover:text-[var(--color-ocean-600)] dark:hover:text-[var(--color-ocean-400)] hover:underline"
                      title="Edit subscription"
                    >
                      {sub.name}
                    </button>
                    {sub.show && (
                      <Link
                        to={`/shows/${sub.show.id}`}
                        className="block text-xs text-[var(--color-ocean-600)] dark:text-[var(--color-ocean-400)] hover:underline"
                      >
                        {sub.show.title}
                      </Link>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <button
                      onClick={() => patch.mutate({ id: sub.id, update: { enabled_in_config: !sub.enabled_in_config } })}
                      className={`w-10 h-5 rounded-full transition-colors ${sub.enabled_in_config ? 'bg-green-500' : 'bg-gray-300 dark:bg-gray-700'}`}
                      title={sub.enabled_in_config
                        ? 'In config — included when you Publish. Click to leave it out.'
                        : 'Not in config — left out when you Publish. Click to include it.'}
                      aria-label={sub.enabled_in_config ? 'In config — click to leave out' : 'Not in config — click to include'}
                      aria-pressed={sub.enabled_in_config}
                    >
                      <span className={`block w-4 h-4 bg-white rounded-full shadow transform transition-transform mx-0.5 ${sub.enabled_in_config ? 'translate-x-5' : 'translate-x-0'}`} />
                    </button>
                  </td>
                  <td className="px-3 py-2">
                    {notInConfig ? (
                      <span
                        title="Not in the config yet. Turn on In config to include it in the next publish."
                        className="cursor-default"
                      >
                        <Badge color="bg-gray-100 text-gray-400 dark:bg-gray-800 dark:text-gray-500">not in config</Badge>
                      </span>
                    ) : (
                      <DownloaderState
                        active={sub.active}
                        published={hasKey}
                        onToggle={() => patch.mutate({ id: sub.id, update: { active: !sub.active } })}
                      />
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex gap-2 items-center">
                      <button onClick={() => setEditSub(sub)} className="text-xs text-gray-500 dark:text-gray-400 hover:underline">Edit</button>
                      <button onClick={() => setPreviewSub(sub)} className="text-xs text-gray-500 dark:text-gray-400 hover:underline">Preview</button>
                      {!sub.enabled_in_config && (
                        <button
                          onClick={() => { if (confirm(`Delete subscription "${sub.name}"?`)) del.mutate(sub.id) }}
                          className="text-xs text-red-400 hover:underline"
                        >
                          Delete
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        {subs.length === 0 && (
          <p className="text-center text-gray-400 dark:text-gray-500 py-8 text-sm">No subscriptions match the filter.</p>
        )}
      </div>
    </>
  )
}
