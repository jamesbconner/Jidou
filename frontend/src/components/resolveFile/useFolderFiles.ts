import { useGroupFiles, type GroupFiles } from '@/components/resolveFile/useGroupFiles'
import type { FileRead } from '@/types/api'

interface FolderFiles extends GroupFiles {
  /** Name of the folder the current file sits in ('' when the group does not apply). */
  folderName: string
  /** True when the folder group applies: an unmatched file with no parsed name and a folder. */
  active: boolean
}

/**
 * Finds the other unmatched files with no parsed name that sit in the same folder as
 * `file`, with a checked set that defaults to "all".
 *
 * Files with a parsed name keep the parsed-name group (`useSimilarFiles`); no request is
 * made unless the file is unmatched, has no parsed name and has a folder.
 */
export function useFolderFiles(file: FileRead): FolderFiles {
  const folderPath = file.folder_path ?? ''
  const active =
    file.status === 'unmatched' && (file.parsed_show_name?.trim() ?? '') === '' && folderPath !== ''
  return {
    folderName: active ? (file.folder_name ?? '') : '',
    active,
    ...useGroupFiles(file, active ? { noParsedName: true, folderPath } : null),
  }
}
