import { useState } from 'react'
import { useAssignFilesToShow, useRematchFile, type AssignOutcome } from '@/hooks/useFiles'
import type { FileMatchRequest, FileRead } from '@/types/api'

interface Args {
  file: FileRead
  /** Similar files to assign to the same show as `file`; empty for a single match. */
  others: FileRead[]
  /** Called once everything succeeded, or after a reset. */
  onDone: () => void
}

/**
 * Confirm-button text for a decision covering `fileCount` files.
 *
 * @param fileCount The current file plus the checked similar files.
 * @param progress Sequence progress, or null when idle.
 */
export function confirmLabels(
  fileCount: number,
  progress: { done: number; total: number } | null,
): { confirm: string; pending: string } {
  return {
    confirm: fileCount > 1 ? `Confirm match for ${fileCount} files` : 'Confirm match',
    pending: progress ? `Assigning ${progress.done} of ${progress.total}…` : 'Matching…',
  }
}

/**
 * Submits a Resolve dialog decision.
 *
 * A single file goes through the existing rematch mutation unchanged. With
 * similar files, the sequence runs through `useAssignFilesToShow`; a failure
 * on the first file surfaces as `error`, and failures on later files as an
 * `outcome` for the result panel.
 */
export function useResolveSubmit({ file, others, onDone }: Args) {
  const rematch = useRematchFile()
  const assign = useAssignFilesToShow()
  const [outcome, setOutcome] = useState<AssignOutcome | null>(null)
  const [assignError, setAssignError] = useState<unknown>(null)

  function submit(payload: FileMatchRequest) {
    if (others.length === 0) {
      rematch.mutate({ id: file.id, payload }, { onSuccess: onDone })
      return
    }
    setAssignError(null)
    assign
      .assign({ file, payload, others })
      .then((result) => (result.failures.length > 0 ? setOutcome(result) : onDone()))
      .catch(setAssignError)
  }

  function reset() {
    rematch.mutate({ id: file.id, payload: {} }, { onSuccess: onDone })
  }

  return {
    submit,
    reset,
    /** `onDone` as a close handler that is a no-op while a multi-file sequence runs. */
    close: assign.isRunning ? () => {} : onDone,
    outcome,
    error: rematch.error ?? assignError,
    pending: rematch.isPending || assign.isRunning,
    /** True only while a multi-file sequence runs; closing must be blocked. */
    running: assign.isRunning,
    /** Footer text for the confirm button, idle and while running. */
    labels: confirmLabels(1 + others.length, assign.progress),
  }
}
