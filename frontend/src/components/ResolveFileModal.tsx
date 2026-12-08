import { useState } from 'react'
import { useConfig } from '@/hooks/useConfig'
import { useLibraryIndex } from '@/hooks/useShows'
import { Modal } from '@/components/ui/Modal'
import { AssignResult } from '@/components/resolveFile/AssignResult'
import { CandidateList } from '@/components/resolveFile/CandidateList'
import { ResolveConfirm } from '@/components/resolveFile/ResolveConfirm'
import { SimilarFilesOffer } from '@/components/resolveFile/SimilarFilesOffer'
import { RememberFolderOption } from '@/components/resolveFile/RememberFolderOption'
import { useResolveGroup } from '@/components/resolveFile/useResolveGroup'
import { useResolveSubmit } from '@/components/resolveFile/useResolveSubmit'
import {
  deriveSearchMode,
  useResolveCandidates,
} from '@/components/resolveFile/useResolveCandidates'
import { year } from '@/components/resolveFile/year'
import {
  ExistingShowPanel,
  FileInfo,
  LocalMatches,
  MatchError,
  ResolveFooter,
  ResolveHeader,
  canConfirmMatch,
  SearchControls,
  parseTmdbId,
  type ExistingShow,
} from '@/components/resolveFile/ResolveSections'
import { toContainerPath, sanitizeFolderName } from '@/utils/paths'
import type { FileRead, TmdbSuggestion, ContentType, ShowSearchResult } from '@/types/api'

interface Props {
  file: FileRead
  onClose: () => void
}

export function ResolveFileModal({ file, onClose }: Props) {
  const [selected, setSelected] = useState<TmdbSuggestion | null>(null)
  const [selectedLocal, setSelectedLocal] = useState<ShowSearchResult | null>(null)
  const [contentType, setContentType] = useState<ContentType>('anime')
  const [folderName, setFolderName] = useState('')
  const [searchQuery, setSearchQuery] = useState('')
  // Only the TMDB-ID switch is explicit; text search is entered by typing, so
  // the effective mode below is derived from the box instead of a second flag.
  const [byId, setById] = useState(false)
  const [tmdbIdQuery, setTmdbIdQuery] = useState('')
  const [tmdbIdMediaType, setTmdbIdMediaType] = useState<'tv' | 'movie'>('tv')

  const { data: config } = useConfig()

  // Title search returns many unrelated results for common-word titles (e.g.
  // "Green Green" surfaces "Green Acres", "Green Lantern", …), so a direct
  // TMDB-ID lookup is offered as a precise alternative.
  const parsedTmdbId = parseTmdbId(tmdbIdQuery)
  const searchMode = deriveSearchMode(byId, searchQuery)

  const {
    mode: activeMode,
    candidates,
    isLoading,
    error: candidatesError,
    localCandidates,
    localLoading,
  } = useResolveCandidates({
    mode: searchMode,
    fileId: file.id,
    query: searchQuery,
    tmdbId: parsedTmdbId,
    tmdbMediaType: tmdbIdMediaType,
    parsedName: file.parsed_show_name ?? '',
  })

  const libraryIndex = useLibraryIndex()

  const group = useResolveGroup(file)
  const submit = useResolveSubmit({ file, others: group.checkedFiles, onDone: onClose })
  // Closing is blocked while a multi-file sequence runs, so it is never abandoned half-sent.
  const guardedClose = submit.close

  // Selecting a result: snap content type (movies -> 'movie', everything else
  // defaults to 'anime'), suggest a folder name, and reset folderEdited so
  // that suggestion isn't immediately treated as a user edit. selected only
  // changes from the one click handler below, so this lives there directly
  // instead of in an effect.
  function selectSuggestion(suggestion: TmdbSuggestion) {
    setSelected(suggestion)
    setSelectedLocal(null)
    setContentType(suggestion.media_type === 'movie' ? 'movie' : 'anime')
    setFolderName(sanitizeFolderName(suggestion.title ?? ''))
  }

  function selectLocal(show: ShowSearchResult) {
    setSelectedLocal(show)
    setSelected(null)
  }

  // The show this file will be assigned to when it already exists locally:
  // either picked directly from the library, or a TMDB pick whose TMDB id is
  // already tracked. In both cases the existing folder is used as-is instead
  // of deriving a new one from the TMDB title.
  const libraryMatch: ExistingShow | null = selected
    ? (libraryIndex.get(`${selected.tmdb_id}:${selected.media_type}`) ?? null)
    : null
  const existing: ExistingShow | null = selectedLocal ?? libraryMatch
  const selectedTitle = selectedLocal?.title ?? selected?.title ?? null
  const selectedYear = year(selectedLocal?.release_date ?? selected?.first_air_date)
  const canConfirm = canConfirmMatch(
    submit.pending || group.isLoading,
    existing,
    Boolean(selected && folderName.trim() && config),
  )

  function handleConfirm() {
    if (existing) {
      if (!existing.local_path) return
      submit.submit({ show_id: existing.id, ...group.matchOptions })
      return
    }
    if (!selected || !config) return
    const containerPath = folderName.trim()
      ? toContainerPath(contentType, folderName.trim(), config.media_paths)
      : undefined
    submit.submit({
      tmdb_id: selected.tmdb_id,
      tmdb_media_type: (selected.media_type === 'tv' || selected.media_type === 'movie')
        ? selected.media_type
        : undefined,
      local_path: containerPath,
      content_type: contentType,
      ...group.matchOptions,
    })
  }

  if (submit.outcome) {
    return (
      <Modal
        onClose={onClose}
        tone="dark"
        maxWidth="2xl"
        labelledBy="resolve-file-title"
        className="overflow-hidden flex flex-col max-h-[90vh]"
      >
        <ResolveHeader onClose={onClose} />
        <div className="overflow-y-auto flex-1 px-5 py-4 space-y-5">
          <FileInfo file={file} />
          <AssignResult outcome={submit.outcome} onClose={onClose} />
        </div>
      </Modal>
    )
  }

  return (
    <Modal
      onClose={guardedClose}
      tone="dark"
      maxWidth="2xl"
      labelledBy="resolve-file-title"
      className="overflow-hidden flex flex-col max-h-[90vh]"
    >
        <ResolveHeader onClose={guardedClose} />

        <div className="overflow-y-auto flex-1 px-5 py-4 space-y-5">
          <FileInfo file={file} />

          <SimilarFilesOffer
            group={group.offerGroup}
            files={group.files}
            total={group.total}
            checkedIds={group.checkedIds}
            onChange={group.setChecked}
            disabled={submit.pending}
          />

          {group.folderName !== null && (
            <RememberFolderOption
              folderName={group.folderName}
              checked={group.rememberFolder}
              onChange={group.setRememberFolder}
              disabled={submit.pending}
            />
          )}

          <LocalMatches
            loading={localLoading}
            candidates={localCandidates}
            selectedId={selectedLocal?.id}
            mediaPaths={config?.media_paths}
            onSelect={selectLocal}
          />

          <SearchControls
            mode={searchMode}
            onSearchById={() => setById(true)}
            onBackToSuggestions={() => {
              setById(false)
              setSearchQuery('')
            }}
            query={searchQuery}
            onQueryChange={setSearchQuery}
            tmdbIdQuery={tmdbIdQuery}
            onTmdbIdQueryChange={setTmdbIdQuery}
            tmdbIdMediaType={tmdbIdMediaType}
            onTmdbIdMediaTypeChange={setTmdbIdMediaType}
          />

          {/* TMDB results grid */}
          <CandidateList
            mode={activeMode}
            candidates={candidates}
            isLoading={isLoading}
            error={candidatesError}
            selected={selected}
            onSelect={selectSuggestion}
          />

          {/* Selected show details + path config */}
          {existing && (
            <ExistingShowPanel
              existing={existing}
              fromLibraryPick={selectedLocal != null}
              title={selectedTitle}
              yearText={selectedYear}
              mediaPaths={config?.media_paths}
            />
          )}

          {selected && !existing && (
            <ResolveConfirm
              selected={selected}
              contentType={contentType}
              folderName={folderName}
              mediaPaths={config?.media_paths}
              onContentTypeChange={setContentType}
              onFolderNameChange={setFolderName}
            />
          )}

          {/* Error */}
          {submit.error != null && <MatchError error={submit.error} />}
        </div>

        <ResolveFooter
          pending={submit.pending}
          canConfirm={canConfirm}
          confirmLabel={submit.labels.confirm}
          pendingLabel={submit.labels.pending}
          closeDisabled={submit.running}
          onReset={submit.reset}
          onClose={guardedClose}
          onConfirm={handleConfirm}
        />
    </Modal>
  )
}
