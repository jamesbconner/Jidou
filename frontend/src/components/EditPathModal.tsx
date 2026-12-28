import { useState, useEffect } from 'react'
import { useConfig } from '@/hooks/useConfig'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'
import { toHostPath, toContainerPath, parseContainerPath } from '@/utils/paths'
import type { ContentType } from '@/types/api'

export function EditPathModal({
  current,
  onSave,
  onClose,
  isPending,
  error,
}: {
  current: string | null
  onSave: (path: string | null) => void
  onClose: () => void
  isPending: boolean
  error?: string | null
}) {
  const { data: config } = useConfig()

  const mediaPaths = config?.media_paths
  const parsed = mediaPaths ? parseContainerPath(current, mediaPaths) : null
  const [contentType, setContentType] = useState<ContentType>(parsed?.contentType ?? 'tv')
  const [folderName, setFolderName] = useState(parsed?.folderName ?? '')

  // Re-parse when mediaPaths loads after mount — mediaPaths is async (a
  // query result), so this can't be a same-render derivation.
  useEffect(() => {
    if (!mediaPaths) return
    const p = parseContainerPath(current, mediaPaths)
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setContentType(p.contentType)
    setFolderName(p.folderName)
  }, [mediaPaths]) // eslint-disable-line react-hooks/exhaustive-deps

  const hostPreview = mediaPaths && folderName.trim()
    ? toHostPath(toContainerPath(contentType, folderName.trim(), mediaPaths), mediaPaths)
    : null

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!mediaPaths) return
    if (!folderName.trim()) { onSave(null); return }
    onSave(toContainerPath(contentType, folderName.trim(), mediaPaths))
  }

  return (
    <Modal onClose={onClose} tone="light" className="p-6">
        <h3 className="font-semibold mb-4 text-gray-900 dark:text-gray-100">Edit Local Path</h3>
        <form onSubmit={handleSubmit} className="space-y-4">
          {/* Content type — determines which volume base is used */}
          <div className="space-y-1">
            <label className="text-sm text-gray-600 dark:text-gray-300">Content type</label>
            <div className="flex gap-4">
              {(['anime', 'tv', 'movie'] as ContentType[]).map((t) => (
                <label key={t} className="flex items-center gap-1.5 text-sm cursor-pointer">
                  <input
                    type="radio"
                    name="edit_content_type"
                    value={t}
                    checked={contentType === t}
                    onChange={() => setContentType(t)}
                    className="accent-[var(--color-ocean-600)]"
                  />
                  {t.charAt(0).toUpperCase() + t.slice(1)}
                </label>
              ))}
            </div>
          </div>

          {/* Show folder name */}
          <div className="space-y-1">
            <label className="text-sm text-gray-600 dark:text-gray-300">Show folder name</label>
            <input
              value={folderName}
              onChange={(e) => setFolderName(e.target.value)}
              className="border rounded px-3 py-2 text-sm w-full font-mono dark:bg-gray-800 focus:outline-none focus:ring-2 focus:ring-blue-500"
              placeholder="Show Name"
              autoFocus
            />
            {hostPreview && (
              <p className="text-xs text-gray-500 dark:text-gray-400 font-mono">{hostPreview}</p>
            )}
          </div>

          {error && (
            <p role="alert" className="text-xs text-red-600 dark:text-red-400">
              {error}
            </p>
          )}

          <div className="flex gap-2 justify-end">
            <Button type="button" onClick={onClose} disabled={isPending} variant="secondary" tone="light" size="md">
              Cancel
            </Button>
            <Button type="submit" disabled={isPending || !mediaPaths} variant="primary" tone="light" size="md">
              {isPending ? 'Saving…' : folderName.trim() ? 'Save' : 'Clear path'}
            </Button>
          </div>
        </form>
    </Modal>
  )
}
