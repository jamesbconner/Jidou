import { useState } from 'react'
import { useFiles, type FilesListParams } from '@/hooks/useFiles'
import type { FileRead } from '@/types/api'

/** Most files of one group fetched at once; the offer says "N of TOTAL" beyond this. */
export const SIMILAR_FILES_LIMIT = 200

export interface GroupFiles {
  /** Other unmatched files in the group, newest first (the current file excluded). */
  files: FileRead[]
  /** Server-side count of those files (may exceed `files.length`). */
  total: number
  /** Ids currently checked; every listed file starts checked. */
  checkedIds: ReadonlySet<number>
  setChecked: (next: ReadonlySet<number>) => void
  checkedFiles: FileRead[]
  /** True while the list is being fetched; confirming then would skip files not yet listed. */
  isLoading: boolean
}

/**
 * Lists the other unmatched files that belong with `file` under `filter`, with a
 * checked set that defaults to "all".
 *
 * @param file The file being resolved; it is always part of its own group.
 * @param filter Extra list filters, or null when the group does not apply (no request is made).
 */
export function useGroupFiles(
  file: FileRead,
  filter: Pick<FilesListParams, 'parsedShowName' | 'noParsedName' | 'folderPath'> | null,
): GroupFiles {
  const { data, isLoading } = useFiles(
    { status: 'unmatched', ...filter, limit: SIMILAR_FILES_LIMIT, offset: 0 },
    { enabled: filter !== null },
  )
  const [unchecked, setUnchecked] = useState<ReadonlySet<number>>(new Set())

  const files = (data?.data ?? []).filter((f) => f.id !== file.id)
  // The current file always belongs to its own group, so it is one of `total`.
  const total = Math.max(0, (data?.total ?? 0) - 1)
  const checkedIds = new Set(files.filter((f) => !unchecked.has(f.id)).map((f) => f.id))

  return {
    files,
    total,
    checkedIds,
    setChecked: (next) => setUnchecked(new Set(files.filter((f) => !next.has(f.id)).map((f) => f.id))),
    checkedFiles: files.filter((f) => checkedIds.has(f.id)),
    isLoading,
  }
}
