import { useMemo } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { api } from '@/api/client'
import { dashboardKeys } from '@/hooks/useDashboard'
import { rssKeys } from '@/hooks/useRss'
import type {
  ShowList,
  ShowIndexEntry,
  ShowSearchResult,
  ShowRead,
  ShowCreate,
  ShowPatch,
  ShowPaths,
  EpisodeList,
  EpisodeGroupSummary,
  EpisodeGroupApplyResponse,
  TmdbSearchResponse,
  TmdbDetailsResult,
  DiscoverResult,
  ScannedFileMatch,
  PosterOption,
} from '@/types/api'

export type ShowSortOrder =
  | 'title_asc'
  | 'title_desc'
  | 'added_desc'
  | 'added_asc'
  | 'release_desc'
  | 'release_asc'
  | 'last_aired_desc'
  | 'rating_desc'
  | 'episodes_desc'
  | 'episodes_added_desc'

export const SHOW_SORT_LABELS: Record<ShowSortOrder, string> = {
  title_asc: 'Title A → Z',
  title_desc: 'Title Z → A',
  added_desc: 'Recently Added',
  added_asc: 'Oldest Added',
  release_desc: 'Newest Release',
  release_asc: 'Oldest Release',
  last_aired_desc: 'Recently Aired',
  rating_desc: 'Highest Rated',
  episodes_desc: 'Most Episodes',
  episodes_added_desc: 'Recently Added Episodes',
}

export const showKeys = {
  all: ['shows'] as const,
  list: (sort?: ShowSortOrder, limit?: number) =>
    [...showKeys.all, 'list', sort ?? 'title_asc', limit ?? 500] as const,
  // Under showKeys.all, so every show mutation that invalidates the list
  // also refreshes the index.
  index: () => [...showKeys.all, 'index'] as const,
  detail: (id: number) => [...showKeys.all, 'detail', id] as const,
  similar: (id: number, count?: number | null, includeExternal?: boolean | null) =>
    [...showKeys.all, 'detail', id, 'similar', count ?? null, includeExternal ?? null] as const,
  episodes: (id: number) => [...showKeys.all, 'episodes', id] as const,
  episodeGroups: (id: number) => [...showKeys.all, 'episode-groups', id] as const,
  posters: (id: number) => [...showKeys.all, 'posters', id] as const,
  backdrops: (id: number) => [...showKeys.all, 'backdrops', id] as const,
  trending: () => ['tmdb', 'trending'] as const,
  search: (q: string, mediaType?: string) => ['tmdb', 'search', q, mediaType ?? null] as const,
  localSearch: (q: string) => [...showKeys.all, 'local-search', q] as const,
  discover: () => ['tmdb', 'discover'] as const,
  tmdbDetails: (tmdbId: number, mediaType: string) =>
    ['tmdb', 'details', tmdbId, mediaType] as const,
}

export function useShows(sort: ShowSortOrder = 'title_asc', limit = 500) {
  return useQuery({
    queryKey: showKeys.list(sort, limit),
    queryFn: () => api.get<ShowList[]>(`/shows?sort=${sort}&limit=${limit}`),
  })
}

/**
 * The lightweight library index (`GET /shows/index`): one entry per show with
 * just the fields pickers and library lookups need, ordered by title then id.
 * Use this instead of `useShows(..., 10000)` whenever the per-show counts and
 * TMDB metadata of the full list are not rendered.
 */
export function useShowIndex() {
  return useQuery({
    queryKey: showKeys.index(),
    queryFn: () => api.get<ShowIndexEntry[]>('/shows/index'),
  })
}

export function useShow(id: number) {
  return useQuery({
    queryKey: showKeys.detail(id),
    queryFn: () => api.get<ShowRead>(`/shows/${id}`),
  })
}

export function useShowEpisodes(showId: number) {
  return useQuery({
    queryKey: showKeys.episodes(showId),
    queryFn: () => api.get<EpisodeList[]>(`/shows/${showId}/episodes`),
  })
}

export function useEpisodeGroups(showId: number) {
  return useQuery({
    queryKey: showKeys.episodeGroups(showId),
    queryFn: () => api.get<EpisodeGroupSummary[]>(`/shows/${showId}/episode-groups`),
  })
}

export function useApplyEpisodeGroup(showId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (groupId: string) =>
      api.post<EpisodeGroupApplyResponse>(`/shows/${showId}/episode-groups/${groupId}/apply`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: showKeys.all })
      // Episode count/tracking changed materially -- same cache-namespace
      // gap as useRematchShow, which this mutation is functionally similar to.
      qc.invalidateQueries({ queryKey: dashboardKeys.all })
    },
  })
}

export function useShowPosters(showId: number, opts: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: showKeys.posters(showId),
    queryFn: () => api.get<PosterOption[]>(`/shows/${showId}/images/posters`),
    enabled: opts.enabled ?? true,
  })
}

export function useShowBackdrops(showId: number, opts: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: showKeys.backdrops(showId),
    queryFn: () => api.get<PosterOption[]>(`/shows/${showId}/images/backdrops`),
    enabled: opts.enabled ?? true,
  })
}

export function useTmdbTrending(mediaType = 'tv') {
  return useQuery({
    queryKey: showKeys.trending(),
    queryFn: () => api.get<TmdbSearchResponse>(`/shows/tmdb/trending?media_type=${mediaType}`),
  })
}

/**
 * Search the local library by title, alias, sys_name or folder name.
 * Distinct from `useTmdbSearch`, which searches TMDB's catalog.
 */
export function useLocalShowSearch(query: string, limit = 20) {
  const trimmed = query.trim()
  return useQuery({
    queryKey: showKeys.localSearch(trimmed),
    queryFn: () =>
      api.get<ShowSearchResult[]>(
        `/shows/search?query=${encodeURIComponent(trimmed)}&limit=${limit}`,
      ),
    enabled: trimmed.length >= 2,
  })
}

export function useTmdbSearch(query: string, mediaType?: string) {
  return useQuery({
    queryKey: showKeys.search(query, mediaType),
    queryFn: () =>
      api.get<TmdbSearchResponse>(
        `/shows/tmdb/search?query=${encodeURIComponent(query)}${mediaType ? `&media_type=${mediaType}` : ''}`,
      ),
    enabled: query.length >= 2,
  })
}

/**
 * Look up a single show or movie directly by TMDB ID, bypassing title search.
 * Used by the file-resolution search modal's "search by TMDB ID" mode, where
 * a title search returns too many unrelated results to find the right match
 * (e.g. common words like "Green" surfacing "Green Acres", "Green Lantern",
 * etc. instead of the intended show).
 */
export function useTmdbDetails(tmdbId: number | null, mediaType: 'tv' | 'movie') {
  return useQuery({
    queryKey: showKeys.tmdbDetails(tmdbId ?? 0, mediaType),
    queryFn: () =>
      api.get<TmdbDetailsResult>(`/shows/tmdb/${tmdbId}?media_type=${mediaType}`),
    enabled: tmdbId !== null && tmdbId > 0,
    retry: false,
  })
}

export function useTmdbDiscover(limit = 40) {
  return useQuery({
    queryKey: showKeys.discover(),
    queryFn: () => api.get<DiscoverResult[]>(`/shows/tmdb/discover?limit=${limit}`),
    staleTime: 60 * 60 * 1000,
  })
}

/**
 * TMDB titles similar to a given show, for the detail page's "Similar Titles"
 * carousel. The backend merges TMDB recommendations + similar and honours the
 * runtime `similar_titles_*` settings.
 *
 * `opts.enabled` (from `useAppSettings().similar_titles_enabled`) skips the
 * request entirely when the feature is off. `count` / `includeExternal` are the
 * other two settings: they aren't sent as params (the backend reads them from
 * the DB), but they're folded into the query key so saving either setting
 * refetches instead of showing the previous list until `staleTime` expires.
 */
export function useSimilarShows(
  showId: number,
  opts: { enabled?: boolean; count?: number | null; includeExternal?: boolean | null } = {},
) {
  const { enabled = true, count = null, includeExternal = null } = opts
  return useQuery({
    queryKey: showKeys.similar(showId, count, includeExternal),
    queryFn: () => api.get<DiscoverResult[]>(`/shows/${showId}/similar`),
    enabled: enabled && Number.isFinite(showId),
    staleTime: 60 * 60 * 1000,
  })
}

/**
 * Map of `${tmdb_id}:${media_type}` -> index entry for every show already in
 * the library, built from the lightweight `GET /shows/index`.
 *
 * The DB enforces uniqueness on tmdb_id alone (no media_type column in the
 * constraint), so Jidou's own show list can never contain two rows sharing a
 * tmdb_id. But a TMDB *search result* spans TMDB's full catalog, where a tv
 * item and a movie item legitimately share the same raw numeric id -- TMDB
 * uses separate id namespaces per media type. Comparing a search result
 * against the library by tmdb_id alone can therefore match the wrong
 * already-tracked show (e.g. a tv show and an unrelated movie that happen to
 * share a numeric id). Keying by `tmdb_id:media_type` avoids that collision
 * when cross-referencing search results against the library.
 */
export function useLibraryIndex() {
  const { data: allShows = [] } = useShowIndex()
  return useMemo(
    () => new Map(allShows.map((s) => [`${s.tmdb_id}:${s.media_type}`, s])),
    [allShows],
  )
}

export function useCreateShow() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (payload: ShowCreate) => api.post<ShowRead>('/shows', payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: showKeys.all })
      // A newly added show can appear in the Dashboard's "Recently Added
      // Shows" carousel and introduce a genre not yet in its filter list —
      // that's a separate TanStack Query cache namespace (useDashboard.ts)
      // this mutation would otherwise never tell to refetch.
      qc.invalidateQueries({ queryKey: dashboardKeys.all })
    },
  })
}

export function useUpdateShowPaths(showId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (paths: ShowPaths) => api.put<ShowRead>(`/shows/${showId}/paths`, paths),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: showKeys.all })
    },
  })
}

export function useDeleteShow() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => api.delete<void>(`/shows/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: showKeys.all })
      // Same cache-namespace gap as useCreateShow — without this, a deleted
      // show keeps showing as a dead card in the Dashboard carousels.
      qc.invalidateQueries({ queryKey: dashboardKeys.all })
    },
  })
}

export function useSyncEpisodes() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (showId: number) => api.post<EpisodeList[]>(`/shows/${showId}/sync-episodes`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: showKeys.all })
    },
  })
}

/**
 * Refetch one show's TMDB-owned metadata (status, next/last episode, ratings).
 *
 * Unlike episode sync this can change the title, poster and status shown on
 * cards, so the Dashboard cache is invalidated too -- the same gap
 * useRematchShow closes. The RSS subscriptions and recommendations embed the
 * show's status, so they are refetched as well.
 */
export function useRefreshShowMetadata() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (showId: number) => api.post<ShowRead>(`/shows/${showId}/refresh-metadata`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: showKeys.all })
      qc.invalidateQueries({ queryKey: dashboardKeys.all })
      qc.invalidateQueries({ queryKey: rssKeys.subscriptions() })
      qc.invalidateQueries({ queryKey: rssKeys.recommendations() })
    },
  })
}

export function usePatchShow() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, patch }: { id: number; patch: ShowPatch }) =>
      api.patch<ShowRead>(`/shows/${id}`, patch),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: showKeys.all })
    },
  })
}

export function useRematchShow(showId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ tmdbId, mediaType }: { tmdbId: number; mediaType: string }) =>
      api.post<ShowRead>(`/shows/${showId}/rematch`, { tmdb_id: tmdbId, media_type: mediaType }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: showKeys.all })
      // Same cache-namespace gap as useCreateShow/useDeleteShow — a rematch
      // can change the title/poster/tmdb_id shown in the Dashboard carousels.
      qc.invalidateQueries({ queryKey: dashboardKeys.all })
    },
  })
}

export function useUpdateShowAliases(showId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (aliases: string[]) =>
      api.put<ShowRead>(`/shows/${showId}/aliases`, { aliases }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: showKeys.detail(showId) })
    },
  })
}

/** Replace a show's season names (release name -> season number). */
export function useUpdateSeasonAliases(showId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (seasonAliases: Record<string, number>) =>
      api.put<ShowRead>(`/shows/${showId}/season-aliases`, { season_aliases: seasonAliases }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: showKeys.detail(showId) })
    },
  })
}

/**
 * Turn TMDB Specials (season 0) syncing on or off for a show. Enabling syncs
 * the show's episodes on the server, so the episode data is refreshed too.
 */
export function useSetShowSpecials(showId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (enabled: boolean) =>
      api.put<ShowRead>(`/shows/${showId}/specials`, { enabled }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: showKeys.all })
    },
  })
}

export function useRegenerateShowAliases(showId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.post<ShowRead>(`/shows/${showId}/aliases/regenerate`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: showKeys.detail(showId) })
    },
  })
}

export function useScanShowLocalFiles() {
  return useMutation({
    mutationFn: (showId: number) =>
      api.post<ScannedFileMatch[]>(`/shows/${showId}/scan-local-files`),
  })
}

export function useScanShowLocalMovieFile() {
  return useMutation({
    mutationFn: ({ showId, replace }: { showId: number; replace?: boolean }) =>
      api.post<ScannedFileMatch[]>(
        `/shows/${showId}/scan-local-movie-file${replace ? '?replace=true' : ''}`,
      ),
  })
}

export function useAssignImportEpisode() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({
      showId,
      episodeId,
      filename,
    }: {
      showId: number
      episodeId: number
      filename: string
    }) => api.post(`/shows/${showId}/episodes/${episodeId}/assign-import`, { filename }),
    onSuccess: (_data, { showId }) => {
      qc.invalidateQueries({ queryKey: showKeys.episodes(showId) })
    },
  })
}

export function useClearEpisodeTracking() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ showId, episodeId }: { showId: number; episodeId: number }) =>
      api.delete<EpisodeList>(`/shows/${showId}/episodes/${episodeId}/tracking`),
    onSuccess: (_data, { showId }) => {
      qc.invalidateQueries({ queryKey: showKeys.episodes(showId) })
    },
  })
}

// A show-list card's watched-progress overlay reads ShowList.watched_episode_count,
// so every watched mutation invalidates showKeys.all. That prefix also covers
// the per-show episode list, so no separate episodes call is needed.
function useInvalidateWatched() {
  const qc = useQueryClient()
  return () => {
    qc.invalidateQueries({ queryKey: showKeys.all })
  }
}

export function useSetEpisodeWatched() {
  const invalidate = useInvalidateWatched()
  return useMutation({
    mutationFn: ({ showId, episodeId }: { showId: number; episodeId: number }) =>
      api.post<EpisodeList>(`/shows/${showId}/episodes/${episodeId}/watched`),
    onSuccess: () => invalidate(),
  })
}

export function useClearEpisodeWatched() {
  const invalidate = useInvalidateWatched()
  return useMutation({
    mutationFn: ({ showId, episodeId }: { showId: number; episodeId: number }) =>
      api.delete<EpisodeList>(`/shows/${showId}/episodes/${episodeId}/watched`),
    onSuccess: () => invalidate(),
  })
}

export function useBulkSetEpisodesWatched() {
  const invalidate = useInvalidateWatched()
  return useMutation({
    mutationFn: ({ showId, seasonNumber }: { showId: number; seasonNumber?: number }) =>
      api.post<EpisodeList[]>(`/shows/${showId}/episodes/watched`, {
        season_number: seasonNumber ?? null,
      }),
    onSuccess: () => invalidate(),
  })
}

export function useBulkClearEpisodesWatched() {
  const invalidate = useInvalidateWatched()
  return useMutation({
    mutationFn: ({ showId, seasonNumber }: { showId: number; seasonNumber?: number }) =>
      api.delete<EpisodeList[]>(`/shows/${showId}/episodes/watched`, {
        season_number: seasonNumber ?? null,
      }),
    onSuccess: () => invalidate(),
  })
}
