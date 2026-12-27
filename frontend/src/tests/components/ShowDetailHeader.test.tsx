import { render, screen } from '@testing-library/react'
import { describe, test, expect } from 'vitest'
import { createElement } from 'react'
import { ShowDetailHeader } from '@/components/ShowDetailHeader'
import type { ShowRead } from '@/types/api'
import type { BannerStyle } from '@/hooks/useBannerStyle'

function makeShow(overrides: Partial<ShowRead> = {}): ShowRead {
  return {
    id: 1,
    tmdb_id: 100,
    title: 'Test Show',
    media_type: 'tv',
    release_date: '2020-05-01',
    vote_average: 8.1,
    content_type: null,
    backdrop_path: '/bd.jpg',
    ...overrides,
  } as unknown as ShowRead
}

function renderHeader(style: BannerStyle, show: ShowRead) {
  return render(
    createElement(ShowDetailHeader, {
      show,
      style,
      posterSrc: '/api/images/w500/poster.jpg',
      tmdbUrl: 'https://www.themoviedb.org/tv/100',
      primaryActions: createElement('button', { key: 'p' }, 'PRIMARY'),
      secondaryInfo: createElement('p', { key: 's' }, 'SECONDARY'),
      maintenanceActions: createElement('button', { key: 'm' }, 'MAINT'),
    }),
  )
}

describe('ShowDetailHeader', () => {
  test.each(['hero', 'full'] as const)(
    'style "%s" renders the w1280 backdrop and every action slot',
    (style) => {
      const { container } = renderHeader(style, makeShow())

      expect(container.querySelector('img[src="/api/images/w1280/bd.jpg"]')).toBeInTheDocument()
      expect(screen.getByRole('heading', { name: 'Test Show' })).toBeInTheDocument()
      expect(screen.getByText('PRIMARY')).toBeInTheDocument()
      expect(screen.getByText('SECONDARY')).toBeInTheDocument()
      expect(screen.getByText('MAINT')).toBeInTheDocument()
    },
  )

  test('style "none" renders the plain header with no backdrop', () => {
    const { container } = renderHeader('none', makeShow())

    expect(container.querySelector('img[src*="/api/images/w1280/"]')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Test Show' })).toBeInTheDocument()
    expect(screen.getByText('PRIMARY')).toBeInTheDocument()
  })

  test('a show without a backdrop_path falls back to the plain header for any style', () => {
    const { container } = renderHeader('hero', makeShow({ backdrop_path: null }))

    expect(container.querySelector('img[src*="/api/images/w1280/"]')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Test Show' })).toBeInTheDocument()
  })

  test.each(['hero', 'full'] as const)(
    'style "%s" prefers banner_path over backdrop_path when both are set',
    (style) => {
      const { container } = renderHeader(
        style,
        makeShow({ banner_path: '/banner-override.jpg', backdrop_path: '/bd.jpg' }),
      )

      expect(
        container.querySelector('img[src="/api/images/w1280/banner-override.jpg"]'),
      ).toBeInTheDocument()
      expect(container.querySelector('img[src="/api/images/w1280/bd.jpg"]')).not.toBeInTheDocument()
    },
  )

  test('a show with banner_path but no backdrop_path still renders the banner', () => {
    const { container } = renderHeader(
      'hero',
      makeShow({ backdrop_path: null, banner_path: '/only-banner.jpg' }),
    )

    expect(
      container.querySelector('img[src="/api/images/w1280/only-banner.jpg"]'),
    ).toBeInTheDocument()
  })

  test.each(['hero', 'none'] as const)(
    'style "%s" shows the TMDB status on the metadata line',
    (style) => {
      renderHeader(style, makeShow({ status: 'Returning Series' }))

      expect(screen.getByText(/2020 · tv · Returning Series · ★ 8\.1/)).toBeInTheDocument()
    },
  )

  test('the metadata line omits the status when TMDB has none', () => {
    renderHeader('none', makeShow({ status: null }))

    expect(screen.getByText(/2020 · tv · ★ 8\.1/)).toBeInTheDocument()
  })

  test('hero: the title/actions caption is in normal flow, not an absolute overlay', () => {
    // Regression: an absolutely-positioned overlay inside the aspect-video
    // overflow-hidden card clipped the title when the action row wrapped on
    // narrow viewports. The caption row must grow the card instead.
    renderHeader('hero', makeShow())
    const h1 = screen.getByRole('heading', { name: 'Test Show' })
    // walk up to the flex caption row and assert nothing on the way is absolute
    let el: HTMLElement | null = h1
    for (let i = 0; i < 3 && el; i++) {
      expect(el.className).not.toMatch(/\babsolute\b/)
      el = el.parentElement
    }
  })
})
