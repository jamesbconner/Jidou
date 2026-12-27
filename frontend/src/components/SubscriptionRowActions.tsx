import { Button } from '@/components/ui/Button'
import { Menu } from '@/components/ui/Menu'
import { useRefreshShowMetadata } from '@/hooks/useShows'
import type { RssSubscriptionRead } from '@/types/api'

interface Props {
  sub: RssSubscriptionRead
  onPreview: () => void
  onEdit: () => void
  onDelete: () => void
}

/**
 * A subscription row's actions: refresh the linked show's metadata, and a split
 * button whose main action is Preview, with Edit and Delete behind the arrow.
 *
 * Each row owns its refresh mutation, so progress and errors stay on that row.
 * Delete is offered only while the subscription is left out of the config,
 * matching what the server allows.
 */
export function SubscriptionRowActions({ sub, onPreview, onEdit, onDelete }: Props) {
  const refresh = useRefreshShowMetadata()
  const showId = sub.show?.id

  return (
    <div className="flex flex-col items-end gap-1">
      <div className="flex gap-2 items-center">
        <Button
          type="button"
          size="sm"
          className="whitespace-nowrap disabled:cursor-not-allowed disabled:opacity-50"
          disabled={showId === undefined || refresh.isPending}
          title={
            showId === undefined
              ? 'Link a show to refresh its metadata.'
              : "Fetch the show's latest TMDB details, including its status."
          }
          onClick={() => {
            if (showId !== undefined) refresh.mutate(showId)
          }}
        >
          {refresh.isPending ? 'Refreshing…' : 'Refresh'}
        </Button>
        <div className="flex">
          <Button type="button" size="sm" className="rounded-r-none" onClick={onPreview}>
            Preview
          </Button>
          <Menu
            label={`More actions for ${sub.name}`}
            iconOnly
            floating
            className="h-full rounded-l-none border-l-0"
            items={[
              { label: 'Edit', onSelect: onEdit },
              ...(sub.enabled_in_config ? [] : [{ label: 'Delete', onSelect: onDelete, danger: true }]),
            ]}
          />
        </div>
      </div>
      {refresh.error && (
        <span role="alert" className="text-xs text-red-600 dark:text-red-400 text-right max-w-[13rem]">
          {refresh.error.message}
        </span>
      )}
    </div>
  )
}
