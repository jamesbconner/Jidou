import { useState } from 'react'
import { useSearchParams } from 'react-router'

/**
 * The value of query parameter `name`, if it is one of `allowed`.
 *
 * Read once, at mount: a page uses it to pick its starting filter or tab, and
 * later changes to the URL (or to the page's own controls) do not feed back
 * into it. Matching is exact and case-sensitive; a repeated parameter uses its
 * first value.
 *
 * @param name Query parameter name, for example `status` or `tab`.
 * @param allowed The values the page understands.
 * @returns The allowed value, or null when the parameter is absent or invalid.
 */
export function useInitialUrlChoice<T extends string>(name: string, allowed: readonly T[]): T | null {
  const [params] = useSearchParams()
  const [choice] = useState<T | null>(() => {
    const value = params.get(name)
    return allowed.find((candidate) => candidate === value) ?? null
  })
  return choice
}
