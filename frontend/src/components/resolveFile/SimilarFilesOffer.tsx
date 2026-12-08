import { useId, useState } from 'react'
import type { FileRead } from '@/types/api'

/** How an offer describes the group of files it covers. */
export interface OfferGroup {
  /** The heading after the checkbox, for `count` files. */
  heading: (count: number) => string
  /** The line under the heading. */
  hint: string
}

const noun = (count: number) => (count === 1 ? 'file' : 'files')

/** Files that share the current file's parsed show name. */
export const parsedNameGroup = (parsedName: string): OfferGroup => ({
  heading: (count) => `Also assign ${count} other ${noun(count)} parsed as “${parsedName}”`,
  hint: 'One decision resolves the whole series. The name is added to the show as an alias once.',
})

/** Unmatched files with no parsed name that sit in the current file's folder. */
export const folderGroup = (folderName: string): OfferGroup => ({
  heading: (count) =>
    `Also assign ${count} other unmatched ${noun(count)} in the folder “${folderName}”`,
  hint: 'One decision resolves the whole folder.',
})

interface Props {
  /** What the listed files have in common with the current file. */
  group: OfferGroup
  /** Other unmatched files with that parsed name (the current file excluded). */
  files: FileRead[]
  /** Server-side count of such files; larger than `files.length` when the list is capped. */
  total: number
  checkedIds: ReadonlySet<number>
  onChange: (next: Set<number>) => void
  disabled: boolean
}

/**
 * Offer to assign the chosen show to other unmatched files in the same group
 * (same parsed name, or same folder). A parent checkbox controls all files; a reviewable list lets
 * individual files be excluded.
 */
export function SimilarFilesOffer({ group, files, total, checkedIds, onChange, disabled }: Props) {
  const [open, setOpen] = useState(false)
  const listId = useId()
  const checkedCount = files.filter((f) => checkedIds.has(f.id)).length

  if (files.length === 0) return null

  function toggleOne(id: number, checked: boolean) {
    const next = new Set(checkedIds)
    if (checked) next.add(id)
    else next.delete(id)
    onChange(next)
  }

  return (
    <div className="border border-sky-400/40 bg-sky-400/5 rounded p-3 space-y-2">
      <label className="flex items-start gap-2 text-xs text-zinc-200 cursor-pointer">
        <input
          type="checkbox"
          checked={checkedCount === files.length}
          ref={(el) => {
            if (el) el.indeterminate = checkedCount > 0 && checkedCount < files.length
          }}
          onChange={() => onChange(checkedCount === files.length ? new Set() : new Set(files.map((f) => f.id)))}
          disabled={disabled}
          className="mt-0.5 accent-[var(--color-ocean-500)]"
        />
        <span>
          <span className="font-medium">
            {group.heading(files.length)}
          </span>
          {total > files.length && <span className="text-zinc-400"> ({files.length} of {total})</span>}
          <span className="block text-zinc-400">{group.hint}</span>
        </span>
      </label>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-controls={listId}
        className="text-xs text-[var(--color-ocean-400)] hover:text-[var(--color-ocean-300)] underline underline-offset-2"
      >
        Review the {files.length} {noun(files.length)}
      </button>
      <ul id={listId} hidden={!open} className="max-h-40 overflow-y-auto space-y-1 pl-6">
        {open &&
          files.map((f) => (
            <li key={f.id}>
              <label className="flex items-start gap-2 text-xs font-mono text-zinc-300 break-all cursor-pointer">
                <input
                  type="checkbox"
                  checked={checkedIds.has(f.id)}
                  onChange={(e) => toggleOne(f.id, e.target.checked)}
                  disabled={disabled}
                  className="mt-0.5 accent-[var(--color-ocean-500)]"
                />
                {f.original_filename}
              </label>
            </li>
          ))}
      </ul>
    </div>
  )
}
