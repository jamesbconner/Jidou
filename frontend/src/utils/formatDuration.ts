const UNITS: readonly [seconds: number, singular: string][] = [
  [86400, 'day'],
  [3600, 'hour'],
  [60, 'minute'],
]

/**
 * A duration in whole seconds as the largest unit that divides it evenly, for
 * display (for example 604800 becomes "7 days" and 90 stays "90 seconds").
 *
 * @param seconds A non-negative whole number of seconds.
 * @returns A short phrase, or the plain `"<n>s"` form for a value that is not
 *   a non-negative whole number.
 */
export function formatDuration(seconds: number): string {
  if (!Number.isInteger(seconds) || seconds < 0) return `${seconds}s`
  const unit = seconds === 0 ? undefined : UNITS.find(([size]) => seconds % size === 0)
  const [size, name] = unit ?? [1, 'second']
  const count = seconds / size
  return `${count} ${name}${count === 1 ? '' : 's'}`
}
