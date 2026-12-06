import { useState } from 'react'
import { useFiles } from '@/hooks/useFiles'
import type { FileRead } from '@/types/api'

/** Most similar files fetched at once; the offer says "N of TOTAL" beyond this. */
export const SIMILAR_FILES_LIMIT = 200

interface SimilarFiles {
  /** The current file's parsed name, trimmed ('' when it has none). */
  parsedName: string
  /** Other unmatched files with the same parsed name, newest first. */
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
 * Finds the other unmatched files that share `file`'s parsed show name, with a
 * checked set that defaults to "all".
 *
 * No request is made unless the file is unmatched and has a parsed name.
 */
export function useSimilarFiles(file: FileRead): SimilarFiles {
  const parsedName = file.parsed_show_name?.trim() ?? ''
  const enabled = file.status === 'unmatched' && parsedName !== ''
  const { data, isLoading } = useFiles(
    { status: 'unmatched', parsedShowName: parsedName, limit: SIMILAR_FILES_LIMIT, offset: 0 },
    { enabled },
  )
  const [unchecked, setUnchecked] = useState<ReadonlySet<number>>(new Set())

  const files = (data?.data ?? []).filter((f) => f.id !== file.id)
  // The current file always matches its own parsed name, so it is one of `total`.
  const total = Math.max(0, (data?.total ?? 0) - 1)
  const checkedIds = new Set(files.filter((f) => !unchecked.has(f.id)).map((f) => f.id))

  return {
    parsedName,
    files,
    total,
    checkedIds,
    setChecked: (next) => setUnchecked(new Set(files.filter((f) => !next.has(f.id)).map((f) => f.id))),
    checkedFiles: files.filter((f) => checkedIds.has(f.id)),
    isLoading,
  }
}
