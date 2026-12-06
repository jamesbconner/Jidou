/**
 * Chart colors for the pipeline statuses (the Dashboard donut and its legend).
 *
 * They follow the status badges: a status whose badge echoes a brand accent
 * uses that accent (routed = ocean, matched = seafoam, error = ember), and the
 * rest use the same stock hue as their badge. Brand accents are referenced as
 * CSS variables from index.css so the two cannot drift apart.
 */
const STATUS_COLOURS: Record<string, string> = {
  pending: '#d1d5db',
  discovered: '#94a3b8',
  downloading: '#3b82f6',
  downloaded: '#06b6d4',
  unmatched: '#eab308',
  matched: 'var(--color-seafoam-500)',
  routing: '#a855f7',
  routed: 'var(--color-ocean-500)',
  error: 'var(--color-ember-500)',
}

/** Neutral color for a status the chart does not know yet. */
export const FALLBACK_STATUS_COLOUR = '#64748b'

/**
 * The chart color for a file status.
 *
 * @param status A file status such as `routed` or `error`.
 * @returns A CSS color value; {@link FALLBACK_STATUS_COLOUR} for an unknown status.
 */
export function statusColour(status: string): string {
  return STATUS_COLOURS[status] ?? FALLBACK_STATUS_COLOUR
}
