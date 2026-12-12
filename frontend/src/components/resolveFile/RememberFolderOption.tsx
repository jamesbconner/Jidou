interface Props {
  folderName: string
  checked: boolean
  onChange: (next: boolean) => void
  disabled: boolean
}

/**
 * Opt-in to save the file's folder name as an alias of the chosen show, so the next
 * files from that folder match it without a decision. Off by default: a catch-all
 * folder (such as "Complete") must not become an alias by accident.
 */
export function RememberFolderOption({ folderName, checked, onChange, disabled }: Props) {
  return (
    <label className="flex items-start gap-2 text-xs text-zinc-200 cursor-pointer">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        disabled={disabled}
        className="mt-0.5 accent-[var(--color-ocean-500)]"
      />
      <span>
        <span className="font-medium">Remember the folder “{folderName}” for this show</span>
        <span className="block text-zinc-400">
          Later files from this folder are then matched to the show automatically.
        </span>
      </span>
    </label>
  )
}
