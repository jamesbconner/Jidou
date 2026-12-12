import { useState } from 'react'
import {
  folderGroup,
  parsedNameGroup,
  type OfferGroup,
} from '@/components/resolveFile/SimilarFilesOffer'
import { useFolderFiles } from '@/components/resolveFile/useFolderFiles'
import { useSimilarFiles } from '@/components/resolveFile/useSimilarFiles'
import type { GroupFiles } from '@/components/resolveFile/useGroupFiles'
import type { FileMatchRequest, FileRead } from '@/types/api'

interface ResolveGroup extends GroupFiles {
  /** How the offer describes the group. */
  offerGroup: OfferGroup
  /** The folder the file sits in when the folder group applies, else null. */
  folderName: string | null
  rememberFolder: boolean
  setRememberFolder: (next: boolean) => void
  /** Request fields to add to the first match: `remember_folder` when the box is checked. */
  matchOptions: Pick<FileMatchRequest, 'remember_folder'>
}

/**
 * The group of files the Resolve dialog offers to assign together with `file`.
 *
 * A file with no parsed name is grouped by its folder (and may remember that folder as
 * an alias); one with a parsed name is grouped by that name, exactly as before.
 */
export function useResolveGroup(file: FileRead): ResolveGroup {
  const similar = useSimilarFiles(file)
  const folder = useFolderFiles(file)
  const [rememberFolder, setRememberFolder] = useState(false)
  const group = folder.active ? folder : similar
  return {
    files: group.files,
    total: group.total,
    checkedIds: group.checkedIds,
    setChecked: group.setChecked,
    checkedFiles: group.checkedFiles,
    isLoading: group.isLoading,
    offerGroup: folder.active ? folderGroup(folder.folderName) : parsedNameGroup(similar.parsedName),
    folderName: folder.active ? folder.folderName : null,
    rememberFolder,
    setRememberFolder,
    matchOptions: folder.active && rememberFolder ? { remember_folder: true } : {},
  }
}
