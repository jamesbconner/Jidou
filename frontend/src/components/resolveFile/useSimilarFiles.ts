import { useGroupFiles, SIMILAR_FILES_LIMIT, type GroupFiles } from '@/components/resolveFile/useGroupFiles'
import type { FileRead } from '@/types/api'

export { SIMILAR_FILES_LIMIT }

interface SimilarFiles extends GroupFiles {
  /** The current file's parsed name, trimmed ('' when it has none). */
  parsedName: string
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
  return { parsedName, ...useGroupFiles(file, enabled ? { parsedShowName: parsedName } : null) }
}
