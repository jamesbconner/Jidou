import { render, screen, fireEvent, within } from '@testing-library/react'
import { describe, test, expect, vi } from 'vitest'
import { FeaturesTab, type FeaturesTabProps } from '@/pages/settings/FeaturesTab'

/** The "Dashboard attention" switches: one per issue kind on the Dashboard panel. */

const ISSUE_SWITCHES = [
  { key: 'issues_files_enabled', name: /Files unmatched or errored/, on: true },
  { key: 'issues_shows_enabled', name: /Shows with data-quality problems/, on: true },
  { key: 'issues_missing_episodes_enabled', name: /Aired episodes with no file/, on: true },
  { key: 'issues_orphans_enabled', name: /Orphaned tracking records/, on: true },
  { key: 'issues_failed_tasks_enabled', name: /Tasks that failed in the last 7 days/, on: true },
  { key: 'issues_services_enabled', name: /Failing internal services/, on: true },
  { key: 'issues_schedules_enabled', name: /Switched-off schedules/, on: false },
] as const

const base = {
  similar_titles_enabled: true,
  similar_titles_include_external: true,
  similar_titles_count: 12,
  show_adult_content: false,
  recent_episodes_enabled: true,
  recent_movies_enabled: true,
  recent_episodes_prefer_posters: false,
  dashboard_page_enabled: true,
  calendar_enabled: true,
  discover_enabled: true,
  issues_files_enabled: true,
  issues_shows_enabled: true,
  issues_missing_episodes_enabled: true,
  issues_orphans_enabled: true,
  issues_failed_tasks_enabled: true,
  issues_services_enabled: true,
  issues_schedules_enabled: false,
}

function setup(appSettings: Record<string, unknown> | undefined, pending = false) {
  const mutate = vi.fn()
  const props = {
    appSettings,
    updateAppSettings: { mutate, isPending: pending },
    bannerStyle: 'hero',
    setBannerStyle: vi.fn(),
  } as unknown as FeaturesTabProps
  render(<FeaturesTab {...props} />)
  return { mutate }
}

function attentionCard() {
  const heading = screen.getByRole('heading', { name: 'Dashboard attention' })
  return within(heading.parentElement as HTMLElement)
}

describe('FeaturesTab dashboard attention switches', () => {
  test('are grouped under their own heading, between Dashboard and Optional Pages', () => {
    setup(base)
    const headings = screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)
    expect(headings).toEqual([
      'Show Detail',
      'Dashboard',
      'Dashboard attention',
      'Optional Pages',
    ])
    expect(attentionCard().getAllByRole('switch')).toHaveLength(7)
  })

  test.each(ISSUE_SWITCHES)('$key reflects the saved value', ({ key, name, on }) => {
    setup({ ...base, [key]: !on })
    expect(attentionCard().getByRole('switch', { name })).toHaveProperty('checked', !on)
  })

  test.each(ISSUE_SWITCHES)('$key defaults while settings load (schedules off)', ({ name, on }) => {
    setup(undefined)
    expect(attentionCard().getByRole('switch', { name })).toHaveProperty('checked', on)
  })

  test.each(ISSUE_SWITCHES)('$key sends its own patch when flipped', ({ key, name, on }) => {
    const { mutate } = setup(base)
    fireEvent.click(attentionCard().getByRole('switch', { name }))
    expect(mutate).toHaveBeenCalledTimes(1)
    expect(mutate).toHaveBeenCalledWith({ [key]: !on })
  })

  test('are disabled while a save is pending', () => {
    setup(base, true)
    for (const sw of attentionCard().getAllByRole('switch')) {
      expect(sw).toHaveProperty('disabled', true)
    }
  })
})
