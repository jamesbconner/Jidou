import { useEffect, useMemo, useState } from 'react'
import { useShowEpisodes } from '@/hooks/useShows'
import { useLinkEpisodeFile } from '@/hooks/useFiles'
import { useScanShowLocalFiles } from '@/hooks/useShows'
import { Modal } from '@/components/ui/Modal'
import { Button } from '@/components/ui/Button'
import { buildSeasonMap } from '@/utils/episodeUtils'
import type { EpisodeList, ScannedFileMatch } from '@/types/api'

function pad2(n: number) {
  return String(n).padStart(2, '0')
}

interface Props {
  showId: number
  onClose: () => void
}

type RowOutcome = { kind: 'linked'; episodeId: number } | { kind: 'failed'; message: string }

/** Badge colour for a scan row, driven by its link outcome first, then scan status. */
function badgeClass(outcome: RowOutcome | undefined, status: string): string {
  if (outcome?.kind === 'linked') return 'bg-green-900/40 text-green-400'
  if (status === 'matched') return 'bg-[var(--color-ocean-900)]/40 text-[var(--color-ocean-400)]'
  if (status === 'conflict') return 'bg-amber-900/40 text-amber-400'
  return 'bg-zinc-700 text-zinc-400'
}

interface ScanRowProps {
  row: ScannedFileMatch
  outcome: RowOutcome | undefined
  isPending: boolean
  selected: string
  selectedEp: EpisodeList | undefined
  needsReplace: boolean
  actionable: boolean
  seasons: number[]
  seasonMap: Map<number, EpisodeList[]>
  onSelect: (path: string, value: string) => void
  onLink: (row: ScannedFileMatch) => void
}

/** One scanned file: its status badge, episode picker, Link button and notes. */
function ScanRow({
  row,
  outcome,
  isPending,
  selected,
  selectedEp,
  needsReplace,
  actionable,
  seasons,
  seasonMap,
  onSelect,
  onLink,
}: ScanRowProps) {
  const label = outcome?.kind ?? row.status
  return (
    <div className="bg-zinc-800 rounded p-3 space-y-2 border border-zinc-700">
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="font-mono text-xs text-zinc-200 truncate">
            {row.filename}
          </p>
          <p className="text-[11px] text-zinc-500">
            {row.season != null ? `S${pad2(row.season)}` : 'S?'}
            {row.episode_number != null ? `E${pad2(row.episode_number)}` : 'E?'}
            {row.file_id != null &&
              (row.cleared_by_user ? ' · you changed this file by hand' : ' · known file, not linked')}
            {row.replaces_missing && ' · replaces a missing file'}
          </p>
          {row.note && <p className="text-[11px] text-amber-400">{row.note}</p>}
        </div>
        <span className={`shrink-0 text-[11px] px-1.5 py-0.5 rounded font-medium ${badgeClass(outcome, row.status)}`}>
          {label}
        </span>
      </div>

      {outcome?.kind !== 'linked' && (
        <div className="flex items-center gap-2">
          <select
            value={selected}
            onChange={(e) => onSelect(row.path, e.target.value)}
            disabled={isPending}
            className="flex-1 bg-zinc-900 border border-zinc-600 rounded px-2 py-1 text-xs text-zinc-200 focus:outline-none focus:border-[var(--color-ocean-500)] disabled:opacity-50"
          >
            <option value="">— select episode —</option>
            {seasons.map((sn) => (
              <optgroup key={sn} label={`Season ${sn}`}>
                {(seasonMap.get(sn) ?? [])
                  .sort((a, b) => a.episode_number - b.episode_number)
                  .map((ep) => (
                    <option key={ep.id} value={ep.id}>
                      {`S${pad2(ep.season_number)}E${pad2(ep.episode_number)} — ${ep.name}`}
                      {ep.file_tracked ? ' (taken)' : ''}
                    </option>
                  ))}
              </optgroup>
            ))}
          </select>
          <button
            onClick={() => onLink(row)}
            disabled={!actionable || isPending}
            className={`shrink-0 px-2.5 py-1 text-xs rounded text-white disabled:opacity-40 disabled:cursor-not-allowed transition-colors ${
              needsReplace
                ? 'bg-amber-700 hover:bg-amber-600'
                : 'bg-[var(--color-ocean-600)] hover:bg-[var(--color-ocean-500)]'
            }`}
          >
            {isPending ? 'Linking…' : needsReplace ? 'Link (replace)' : 'Link'}
          </button>
        </div>
      )}
      {selectedEp && needsReplace && outcome?.kind !== 'linked' && (
        <p className="text-[11px] text-amber-500">
          This episode is already tracked — &quot;Link (replace)&quot; unlinks its
          current file first, or pick a different episode instead.
        </p>
      )}
      {outcome?.kind === 'failed' && (
        <p className="text-[11px] text-red-400">{outcome.message}</p>
      )}
    </div>
  )
}

export function ScanLocalFilesModal({ showId, onClose }: Props) {
  const scan = useScanShowLocalFiles()
  const linkFile = useLinkEpisodeFile()
  const { data: episodes = [] } = useShowEpisodes(showId)

  const [selections, setSelections] = useState<Record<string, string>>({})
  // Paths the user has explicitly changed via the <select> — distinct from
  // `selections` itself, so the reseed effect below can tell "user chose
  // this" apart from "auto-seeded from a since-superseded scan" and only
  // preserve the former across a Rescan.
  const [touchedPaths, setTouchedPaths] = useState<Set<string>>(new Set())
  const [pendingPaths, setPendingPaths] = useState<Set<string>>(new Set())
  const [outcomes, setOutcomes] = useState<Record<string, RowOutcome>>({})
  const [bulkPending, setBulkPending] = useState(false)

  useEffect(() => {
    scan.mutate(showId)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showId])

  // Seed each row's picker with its proposed episode on every fresh scan
  // result — except for paths the user has manually touched, which keep
  // their own choice across a Rescan instead of being overwritten.
  useEffect(() => {
    if (!scan.data) return
    // scan.data arrives asynchronously from two different triggers (the
    // mount effect above and the Rescan button), so there's no single
    // event handler to fold this into — this is a genuine sync-with-an-
    // external-async-result effect.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setSelections((prev) => {
      const next = { ...prev }
      for (const row of scan.data!) {
        if (!touchedPaths.has(row.path)) {
          const proposed = row.status === 'matched' && !row.cleared_by_user ? row.episode : null
          next[row.path] = proposed ? String(proposed.id) : ''
        }
      }
      return next
    })
  }, [scan.data, touchedPaths])

  const seasonMap = useMemo(() => buildSeasonMap(episodes), [episodes])
  const seasons = useMemo(() => Array.from(seasonMap.keys()).sort((a, b) => a - b), [seasonMap])
  const episodeById = useMemo(() => new Map(episodes.map((e) => [e.id, e])), [episodes])

  function handleSelectChange(path: string, value: string) {
    setTouchedPaths((prev) => new Set(prev).add(path))
    setSelections((prev) => ({ ...prev, [path]: value }))
  }

  // Episodes linked from this dialog: the scan results still describe them as they were.
  const linkedEpisodeIds = new Set(
    Object.values(outcomes).flatMap((o) => (o.kind === 'linked' ? [o.episodeId] : [])),
  )

  // A tracked episode whose only files are gone is free for the proposed replacement.
  function isTaken(row: ScannedFileMatch, ep: EpisodeList): boolean {
    if (linkedEpisodeIds.has(ep.id)) return true
    return ep.file_tracked && !(row.replaces_missing && row.episode?.id === ep.id)
  }

  // The normal case: the selected episode is free, so a plain link-file
  // call (no replace) succeeds.
  function rowIsSimpleLink(row: ScannedFileMatch): boolean {
    const selected = selections[row.path]
    if (!selected) return false
    const ep = episodeById.get(Number(selected))
    return ep != null && !isTaken(row, ep)
  }

  // The selected episode is already tracked (by a stale file location after
  // a move/season-consolidation, or by something else entirely) — linking
  // here requires replace=true, which unlinks whatever currently tracks it.
  function rowNeedsReplace(row: ScannedFileMatch): boolean {
    const selected = selections[row.path]
    if (!selected) return false
    const ep = episodeById.get(Number(selected))
    return ep != null && isTaken(row, ep)
  }

  function rowIsActionable(row: ScannedFileMatch): boolean {
    return rowIsSimpleLink(row) || rowNeedsReplace(row)
  }

  async function linkRow(row: ScannedFileMatch) {
    const selected = selections[row.path]
    if (!selected) return
    const replace = rowNeedsReplace(row)
    setPendingPaths((prev) => new Set(prev).add(row.path))
    try {
      await linkFile.mutateAsync({
        showId,
        episodeId: Number(selected),
        path: row.path,
        replace,
      })
      setOutcomes((prev) => ({ ...prev, [row.path]: { kind: 'linked', episodeId: Number(selected) } }))
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to link'
      setOutcomes((prev) => ({ ...prev, [row.path]: { kind: 'failed', message } }))
    } finally {
      setPendingPaths((prev) => {
        const next = new Set(prev)
        next.delete(row.path)
        return next
      })
    }
  }

  async function handleConfirmAll() {
    // Bulk-confirm only ever does plain (non-replace) links — replacing an
    // already-tracked episode unlinks whatever it currently points to, which
    // is destructive enough to require an explicit per-row action instead of
    // being swept into a one-click batch.
    const rows = (scan.data ?? []).filter(
      (row) => outcomes[row.path]?.kind !== 'linked' && rowIsSimpleLink(row),
    )
    setBulkPending(true)
    try {
      // Sequential, not concurrent: two rows could target the same episode
      // (manually assigned, or a scan-time collision the backend didn't
      // catch), and firing every link-file call at once would race past the
      // backend's already-tracked check before either commit lands. The
      // backend also takes a row lock (link_episode_file's with_for_update)
      // as defense in depth, but avoiding the race client-side means the
      // user sees an honest per-row result instead of a surprise 422.
      for (const row of rows) {
        await linkRow(row)
      }
    } finally {
      setBulkPending(false)
    }
  }

  const rows = scan.data ?? []
  const actionableCount = rows.filter(
    (row) => outcomes[row.path]?.kind !== 'linked' && rowIsSimpleLink(row),
  ).length

  return (
    <Modal onClose={onClose} tone="dark" maxWidth="3xl" labelledBy="scan-local-files-title" className="flex flex-col max-h-[90vh]">
        <div className="px-5 py-4 border-b border-zinc-700 flex items-center justify-between shrink-0">
          <h2 id="scan-local-files-title" className="text-sm font-semibold text-zinc-100">
            Scan local files
          </h2>
          <button
            onClick={onClose}
            aria-label="Close dialog"
            className="text-zinc-400 hover:text-zinc-200 text-lg leading-none"
          >
            ✕
          </button>
        </div>

        <div className="overflow-y-auto flex-1 px-5 py-4 space-y-3">
          {scan.isPending && <p className="text-sm text-zinc-400">Scanning…</p>}
          {scan.isError && (
            <div className="text-xs text-red-400 bg-red-950/30 border border-red-800/40 rounded px-3 py-2">
              {scan.error instanceof Error ? scan.error.message : 'Scan failed'}
            </div>
          )}
          {scan.isSuccess && rows.length === 0 && (
            <p className="text-sm text-zinc-500">
              No new media files found under this show&apos;s local path.
            </p>
          )}

          {rows.map((row) => {
            const outcome = outcomes[row.path]
            const selected = selections[row.path] ?? ''
            return (
              <ScanRow
                key={row.path}
                row={row}
                outcome={outcome}
                isPending={pendingPaths.has(row.path)}
                selected={selected}
                selectedEp={selected ? episodeById.get(Number(selected)) : undefined}
                needsReplace={rowNeedsReplace(row)}
                actionable={rowIsActionable(row) && outcome?.kind !== 'linked'}
                seasons={seasons}
                seasonMap={seasonMap}
                onSelect={handleSelectChange}
                onLink={linkRow}
              />
            )
          })}
        </div>

        <div className="px-5 py-3 border-t border-zinc-700 flex items-center justify-between shrink-0">
          <button
            onClick={() => scan.mutate(showId)}
            disabled={scan.isPending || bulkPending}
            className="text-xs text-zinc-400 hover:text-zinc-200 disabled:opacity-40"
          >
            Rescan
          </button>
          <div className="flex gap-2">
            <Button onClick={onClose} variant="secondary" tone="dark" size="sm">
              Close
            </Button>
            <Button onClick={handleConfirmAll} disabled={actionableCount === 0 || bulkPending} variant="primary" tone="dark" size="sm">
              {bulkPending ? 'Linking…' : `Confirm All Matched (${actionableCount})`}
            </Button>
          </div>
        </div>
    </Modal>
  )
}
