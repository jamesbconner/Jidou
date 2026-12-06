import { Button } from '@/components/ui/Button'
import type { AssignOutcome } from '@/hooks/useFiles'

/**
 * Outcome of a multi-file assignment that had failures: how many files were
 * assigned and which were not, with the server's reason for each.
 */
export function AssignResult({ outcome, onClose }: { outcome: AssignOutcome; onClose: () => void }) {
  return (
    <div role="status" className="border border-zinc-700 rounded p-3 space-y-2">
      <div className="text-xs font-medium text-zinc-200">
        Assigned {outcome.assigned} of {outcome.total} files.
      </div>
      <div className="text-xs text-zinc-400">
        These could not be assigned and are still unmatched. Resolve them again from the Files table.
      </div>
      <ul className="space-y-1.5">
        {outcome.failures.map((f) => (
          <li key={f.id} className="text-xs">
            <div className="font-mono text-zinc-300 break-all">{f.filename}</div>
            <div className="text-red-400">{f.message}</div>
          </li>
        ))}
      </ul>
      <div className="flex justify-end">
        <Button onClick={onClose} variant="secondary" tone="dark" size="sm">
          Close
        </Button>
      </div>
    </div>
  )
}
