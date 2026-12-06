import { render, screen } from '@testing-library/react'
import { describe, test, expect } from 'vitest'
import { GeneralTab } from '@/pages/settings/GeneralTab'
import type { AppConfig } from '@/types/api'

const config = {
  app_name: 'Jidou',
  debug: false,
  api_key_enabled: false,
  tmdb_api_key_set: true,
  tmdb_base_url: 'https://api.example.test',
  tmdb_rate_limit_per_second: 0.5,
  tmdb_cache_ttl: 604800,
  llm_provider: 'ollama',
  llm_model: 'example-model',
  llm_base_url: null,
  llm_cache_ttl: 86400,
  media_paths: { tv: { container: '/media/tv', host: '/mnt/tv' }, anime: { container: '/media/anime', host: '/mnt/anime' }, movie: { container: '/media/movies', host: '/mnt/movies' } },
} as unknown as AppConfig

describe('GeneralTab', () => {
  test('shows cache lifetimes as readable durations, not raw seconds', () => {
    render(<GeneralTab config={config} />)

    expect(screen.getAllByText('7 days')).toHaveLength(1)
    expect(screen.getAllByText('1 day')).toHaveLength(1)
    expect(screen.queryByText('604800s')).not.toBeInTheDocument()
    expect(screen.queryByText('86400s')).not.toBeInTheDocument()
  })
})
