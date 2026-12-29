# API Reference

Jidou exposes a REST API at `http://localhost:8192` and a WebSocket endpoint for real-time progress.

Interactive documentation (Swagger UI) is available at `/docs`. The OpenAPI spec is at `/openapi.json`.

---

## Authentication

When `JIDOU_API_KEY` is set in `.env`, all `/api` endpoints require the header:

```
X-API-Key: your_key
```

**Exceptions:** `/api/health` and `/api/images/*` are always unauthenticated — health checks need to work before any key is configured, and TMDB poster/backdrop images are loaded via plain `<img src>` tags, which can't send custom headers.

When the key is unset or empty, authentication is disabled entirely. The Docker Compose nginx proxy injects the header automatically for browser traffic — only direct API consumers (curl, scripts, CI) need to add it manually.

---

## Health & Admin

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/health` | Liveness/dependency probe (Postgres, Redis, TMDB/SFTP config) — returns `status`, the running app `version`, `timestamp` and per-service results; 503 when degraded |
| GET | `/api/admin/health` | Deep health check (DB, Redis, Celery worker liveness, TMDB, SFTP, LLM); includes the running app `version` |
| GET | `/api/admin/stats` | Row counts and DQ totals |
| GET | `/api/admin/issues` | What needs attention, for the Dashboard panel: `files` (unmatched, errored), `shows` (data-quality totals), `missing_episodes` (aired episodes with no file, and how many shows), `orphans` (orphaned tracking records), `failed_tasks` (count, latest type and time; last 7 days, cancelled excluded), `services` (failing internal checks with their errors, and when they were checked), `schedules` (names of switched-off schedules). A kind switched off in Settings > Features is `null` and is not computed. Internal health is cached for about 60 s; if Redis is down the worker ping is skipped. No external service (TMDB, SFTP, LLM) is contacted |
| GET | `/api/admin/stats/files-timeline` | Files added per day (last 30 days) |
| GET | `/api/admin/stats/pipeline-status` | File counts by status |
| GET | `/api/admin/cache` | Inspect TMDB response cache entries |
| POST | `/api/admin/cache/flush` | Clear the TMDB response cache (Redis-backed, shared across API and worker processes) |

---

## Dashboard

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/dashboard/recent-shows` | Recently added shows for the dashboard carousel; filter by `content_type`/`genre`, sort by `tracked` or `release`. Always excludes `content_type="movie"` rows |
| GET | `/api/dashboard/recent-movies` | Recently added movies for their own dashboard carousel; same filters/sort |
| GET | `/api/dashboard/recent-episodes` | Recently tracked episodes for the dashboard carousel; same filters/sort |
| GET | `/api/dashboard/genres` | Distinct TMDB genre names across the library, for the genre filter dropdown |

Adult-flagged shows/episodes are excluded from all three carousels unless the `show_adult_content` setting is enabled — this is enforced server-side in SQL, not a client-side filter.

## Settings

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/settings` | Current value of every app setting (`show_adult_content`, `calendar_enabled`, `discover_enabled`, `dashboard_page_enabled`, `recent_episodes_enabled`, `recent_movies_enabled`, `recent_episodes_prefer_posters`, `similar_titles_enabled`, `similar_titles_count`, `similar_titles_include_external`, `metadata_refresh_schedule_enabled`, `metadata_refresh_schedule_hours`, `metadata_refresh_limit_per_run`, and the seven Dashboard attention switches `issues_files_enabled`, `issues_shows_enabled`, `issues_missing_episodes_enabled`, `issues_orphans_enabled`, `issues_failed_tasks_enabled`, `issues_services_enabled`, `issues_schedules_enabled` — on by default except `issues_schedules_enabled`) |
| PATCH | `/api/settings` | Update one or more settings |

---

## Configuration

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/config` | View current config (secrets redacted) |
| POST | `/api/config/test/tmdb` | Test TMDB API key |
| POST | `/api/config/test/sftp` | Test SFTP connectivity |
| POST | `/api/config/test/redis` | Test Redis connectivity |
| POST | `/api/config/test/llm` | Test LLM provider connectivity |

---

## Shows

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/shows` | List tracked shows |
| POST | `/api/shows` | Add a show from TMDB; fetches full details, auto-infers content type, and syncs episodes. 422 if `local_path` is outside the media libraries or `sys_name` is not a single folder name |
| GET | `/api/shows/tmdb/discover` | Personalized discovery feed — TMDB recommendations seeded from the watchlist, trending fallback, library-exclusion applied, cached 24h |
| GET | `/api/shows/{id}` | Get show detail |
| GET | `/api/shows/{id}/similar` | "Similar Titles" for the detail page — merged TMDB recommendations + `/similar`, deduped, self-excluded; honours the `similar_titles_*` settings (disabled → `[]`), assembled list cached 24h |
| GET | `/api/shows/{id}/images/posters` | Candidate posters from TMDB (English + textless) for the poster-picker modal |
| PATCH | `/api/shows/{id}` | Update user-managed fields (`content_type`, `list_poster_path`, `detail_poster_path`, etc.) |
| PUT | `/api/shows/{id}/paths` | Set local filesystem path. 422 if the path is outside the media libraries; `null` clears it |
| PUT | `/api/shows/{id}/aliases` | Replace show aliases list |
| PUT | `/api/shows/{id}/specials` | Turn TMDB Specials (season 0) syncing on or off (`{"enabled": bool}`). Enabling syncs the show's episodes immediately; disabling keeps stored season 0 episodes. 422 for movies |
| PUT | `/api/shows/{id}/season-aliases` | Replace the show's season names (`{"season_aliases": {name: season}}`, seasons 0–999; names lower-cased; empty map clears) |
| DELETE | `/api/shows/{id}` | Remove show and all its data |
| GET | `/api/shows/search` | Search the local library by title, alias, `sys_name`, or folder name (final `local_path` component); ranked exact > prefix > substring, each hit tagged with `matched_on` (`title`/`alias`/`sys_name`/`path`) |
| GET | `/api/shows/tmdb/trending` | Trending TV or movie results from TMDB |
| GET | `/api/shows/tmdb/search` | Search TMDB by title |
| GET | `/api/shows/tmdb/{tmdb_id}` | Fetch TMDB detail for a specific ID |
| POST | `/api/shows/{id}/rematch` | Re-link show to a different TMDB entry |
| POST | `/api/shows/{id}/sync-episodes` | Sync episode metadata from TMDB |
| POST | `/api/shows/{id}/refresh-metadata` | Refresh one show's TMDB-owned metadata (status, next/last episode, counts, ratings) live, bypassing the response cache; never touches `local_path`, aliases, poster overrides or the active episode group |
| POST | `/api/shows/{id}/aliases/regenerate` | Rebuild TMDB + LLM alias sources; preserves user-added aliases |
| POST | `/api/shows/{id}/rss-stub` | Link (or create) an RSS subscription for this show |
| GET | `/api/shows/calendar` | Episodes airing in a date range, across all shows, with computed `tracked`/`missing`/`upcoming` status |
| POST | `/api/shows/calendar/sync-missing` | Re-sync TMDB metadata for every show with a `missing` episode in a date range, to pick up schedule slips; bypasses the TMDB response cache |
| GET | `/api/shows/{id}/episode-groups` | List TMDB alternate episode groupings available for the show |
| POST | `/api/shows/{id}/episode-groups/{group_id}/apply` | Switch the show's episode catalog to a specific TMDB episode grouping (destructive; orphans previously tracked episodes that don't exist in the new grouping) |
| GET | `/api/shows/{id}/episodes` | List episodes for a show |
| POST | `/api/shows/{show_id}/scan-local-files` | Scan the show's own local directory and propose episode matches for files found there; no file is linked. A missed episode refreshes the show from TMDB. 422 if the show folder is outside the media libraries |
| POST | `/api/shows/{show_id}/episodes/{episode_id}/link-file` | Manually link an on-disk file path to an episode, moving the file into its season folder; `replace=true` unlinks whatever currently tracks it first instead of 422ing. 422 unless the path is inside the show folder and that folder is inside a media library |
| POST | `/api/shows/{show_id}/scan-local-movie-file` | Movie counterpart to `scan-local-files`: non-recursive, no episode to resolve against — every file not already linked to *any* show is `matched`. Same 422 for a show folder outside the media libraries |
| POST | `/api/shows/{show_id}/link-movie-file` | Manually link an on-disk file path to a movie; `replace=true` unlinks the movie's existing file first instead of 422ing. Same path rules as `link-file` |
| POST | `/api/shows/{show_id}/episodes/{episode_id}/begin-rematch` | Prepare a tracked episode's backing file for re-matching (download-backed episodes only) |
| POST | `/api/shows/{show_id}/episodes/{episode_id}/assign-import` | Reassign a path-imported episode's tracked filename to a different episode, atomically |
| DELETE | `/api/shows/{show_id}/episodes/{episode_id}/tracking` | Unlink an episode from whatever file currently tracks it (download-backed or import-tracked) |
| POST | `/api/shows/{show_id}/episodes/{episode_id}/watched` | Mark a single episode watched |
| DELETE | `/api/shows/{show_id}/episodes/{episode_id}/watched` | Clear the watched flag on a single episode |
| POST | `/api/shows/{show_id}/episodes/watched` | Mark every episode in a show (or one season) watched |
| DELETE | `/api/shows/{show_id}/episodes/watched` | Clear the watched flag on every episode in a show (or one season) |

**`GET /api/shows/tmdb/discover` query parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `limit` | int | Max results (1–100, default 40) |

**`POST /shows/{show_id}/episodes/{episode_id}/link-file` request body:**
```json
{ "path": "/data/media/tv/Breaking Bad/Season 01/episode.mkv", "replace": false }
```
`path` may be percent-encoded (see [non-UTF-8 filenames](matching-pipeline.md#filenames-and-directory-names-with-non-utf-8-bytes)) if it came verbatim from a `scan-local-files` response. `replace` defaults to `false`; set `true` to unlink whatever currently tracks the episode (download-backed or import-tracked) before linking *path* in its place, instead of getting a 422.

The file is moved into the episode's `Season NN` folder under the show folder before it is linked, never over an existing file (a `.1`, `.2` suffix is added). If the original cannot be deleted, the link is still made and a warning is logged; a later scan then lists the leftover as a `conflict`. A file that already backs another episode (a double episode) is not moved, nor is a symlink. 422 if the file belongs to another show, is still being processed, or cannot be moved.

**`POST /shows/{show_id}/scan-local-files` response — one entry per file found:**
```json
{
  "path": "...", "filename": "...", "file_id": null, "season": 1, "episode_number": 3,
  "episode": { "id": 117, "episode_number": 3, "name": "..." },
  "status": "matched"
}
```
`status` is `matched` (untracked episode, ready to confirm via `link-file`), `unmatched` (no episode resolved), or `conflict` (the proposed episode is already tracked or linked by a different file, or claimed by an earlier row in this scan — confirm via `link-file` with `replace=true`, or pick a different episode). `file_id` is set when Jidou already has a record for the file that links no episode; linking it reuses that record. `cleared_by_user` is true when the user unlinked the file, so a client should not confirm it in bulk. Files whose record links an episode, is ignored, or is still being processed are not listed.

**`POST /shows/{show_id}/scan-local-movie-file` query parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `replace` | bool | When `true`, files are `matched` even if the movie already has a linked file (default `false`, in which case they come back `conflict`) |

**`POST /shows/{show_id}/link-movie-file` request body:**
```json
{ "path": "/data/media/movies/Movie Name (2026).mkv", "replace": false }
```

**`POST`/`DELETE /shows/{show_id}/episodes/watched` request body (bulk):**
```json
{ "season_number": 1 }
```
Omit `season_number` (or pass `null`) to apply the change to every episode in the show. Both bulk routes return the affected episodes, ordered by season and episode number.

**Query parameters for `GET /api/shows`:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `sort` | string | `title_asc`, `title_desc`, `created_asc`, `created_desc` |
| `content_type` | string | Filter by `tv`, `anime`, `movie` |
| `limit` | int | Max results (default 100) |

**`GET`/`POST /api/shows/calendar[/sync-missing]` query parameters:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `start` | date | First date to include (inclusive) |
| `end` | date | Last date to include (inclusive) |
| `today` | date | Caller's local "today", used to compute `tracked`/`missing`/`upcoming`; the frontend always passes the browser's own date |

`sync-missing` re-syncs any show with an episode in range that the calendar currently marks `missing` (aired on/before *today*, no file tracked) — the common cause is TMDB's schedule moving after the episode's `air_date` was already stored. Shows with `track_missing_episodes=false` or with no active, published RSS subscription are skipped, since neither will ever auto-download the episode. Response: Season 0 (Specials) episodes are never counted as missing and never trigger a sync.
```json
{ "shows_synced": 3, "shows_failed": 0, "episodes_upserted": 5 }
```

**`GET /api/shows/{id}/episode-groups` response** — one entry per TMDB alternate grouping (e.g. a combined-episode broadcast order), each flagged `is_active` if it matches the show's current `active_episode_group_id`. 422s for movies, which have no TMDB `episode_groups`.

**`POST /api/shows/{id}/episode-groups/{group_id}/apply` response:**
```json
{ "episodes": [...], "episodes_added": 2, "episodes_removed": 1, "orphaned_file_count": 1, "orphaned_watched_count": 0 }
```
Replaces every `Episode` row for the show with the chosen grouping's episodes. Previously tracked episodes with no equivalent in the new grouping become orphaned tracking records (see [Data Quality](#data-quality--orphaned-tracking-records)) rather than being silently dropped.

---

## Files

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/files` | List files with optional filters |
| POST | `/api/files/verify-paths` | Check which of up to 500 candidate container-side paths still exist on disk (pure filesystem check, no DB access) — used by pickers to filter out stale candidates without waiting for a rescan. Paths outside the library and staging folders are reported as absent |
| GET | `/api/files/unmatched` | List `unmatched` files awaiting manual review |
| GET | `/api/files/{id}` | Get a single file record |
| GET | `/api/files/{id}/tmdb-suggestions` | TMDB search results seeded from the file's `parsed_show_name`, for the Resolve modal |
| PATCH | `/api/files/{id}` | Correct `show_id`, `episode_id`, `status`, or `error_message` |
| POST | `/api/files/{id}/ignore` | Manually exclude an `unmatched`/`error` file from matching forever (kept, not deleted, so it's never re-downloaded) |
| POST | `/api/files/{id}/match` | Manually assign a show; runs heuristic S/E detection. `remember_folder: true` also saves the file's folder name as an alias of the show (only when the file has no parsed name and the folder differs from the show's title). 422 if a supplied `local_path` is outside the media libraries |

**Query parameters for `GET /api/files`:**

| Parameter | Type | Description |
|-----------|------|-------------|
| `status` | string | Filter by `FileStatus` value |
| `show_id` | int | Filter by show |
| `search` | string | Substring match on `original_filename` |
| `show_ignored` | bool | Include `ignored` files (excluded by default); only applies when `status` is unset |
| `parsed_show_name` | string | Only files whose `parsed_show_name` equals this value, ignoring case and surrounding whitespace (the same normalization used for manual-match aliases). A blank value is a 422. |
| `no_parsed_name` | bool | Only files with no parsed show name (null or blank) |
| `folder_path` | string | Only files whose folder has exactly this full path (the file's parent folder below the scan root, with season folders skipped; `folder_path` on each file response). A blank value, or a path that is not inside a scan root, is a 422. |
| `limit` | int | Max results (1–1000, default 50) |
| `offset` | int | Pagination offset |

**Response headers:** `X-Total-Count` contains the total matching record count for pagination.

File responses include read-only `folder_name` and `folder_path`: the folder the file sits in (its parent folder below the scan root, with season folders skipped) and that folder's full path, both `null` when the file has no folder below its scan root.

`missing` is a `FileStatus` reached when a previously-known file's `local_path` no longer exists on disk (renamed/moved/deleted outside the app) — a **Scan Local Files** reconciliation pass sets it, and clears it back to `unmatched`/`matched` if the file reappears at the same path.

---

## Data Quality — Orphaned Tracking Records

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/orphans` | List all orphaned tracking records |
| GET | `/api/orphans/show/{show_id}` | List orphans for a specific show |
| DELETE | `/api/orphans/{id}` | Dismiss without resolving |
| POST | `/api/orphans/{id}/resolve` | Resolve by linking to a specific episode |

**Resolve request body:**
```json
{ "episode_id": 42 }
```

---

## Watchlist

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/watchlist` | List entries |
| POST | `/api/watchlist` | Add show to watchlist (idempotent) |
| GET | `/api/watchlist/{id}` | Get entry |
| PATCH | `/api/watchlist/{id}` | Update `status`, `notes`, or `position` |
| DELETE | `/api/watchlist/{id}` | Remove entry |
| POST | `/api/watchlist/reorder` | Bulk-update positions after drag-to-reorder |

**Watchlist status values:** `planned`, `watching`, `completed`, `on_hold`, `dropped`

---

## Tasks

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/tasks` | List background tasks. Optional filters: `task_type`, `active_only`, and `status` (`pending`, `running`, `completed`, `failed`, `cancelled`; an unknown value is a 400) |
| GET | `/api/tasks/{id}` | Get task status and progress |
| GET | `/api/tasks/count` | Count of tasks, with the same `task_type`, `active_only` and `status` filters as the list |
| POST | `/api/tasks/trigger` | Launch a background task |
| POST | `/api/tasks/{id}/cancel` | Cancel a pending or running task |
| DELETE | `/api/tasks/{id}` | Delete a completed, failed, or cancelled task (400s a pending/running one — cancel first) |

**Trigger request body:**
```json
{
  "task_type": "sync",
  "dry_run": false
}
```

**Task types:** `scan`, `download`, `match`, `route`, `sync`, `seed`, `backfill_show_metadata`, `refresh_show_metadata`, `import`, `db_import`, `rss_import`, `rss_publish`

`POST /api/tasks/trigger` accepts `scan`, `download`, `match`, `route`, `sync`, `seed`, `backfill_show_metadata`, and `refresh_show_metadata` directly. `import`/`db_import`/`rss_import`/`rss_publish` are launched from their own endpoints (`POST /api/import/text`, `POST /api/import/database`, `POST /api/rss/import`, `POST /api/rss/publish`) but still create the same `BackgroundTask` records, tracked and streamed identically.

All task types support `dry_run: true` — validation and planning runs but no files are moved and no tracking data is written. `seed` is triggered from the Settings page, not the Tasks trigger panel.

Every task type streams a structured, append-only `event_log` — one entry per file/directory processed, not just failures or a final summary — viewable live on the Tasks page and replayed from `GET /api/tasks/{id}` after the fact.

---

## Import / Export

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/import/text` | Import shows from a newline-delimited path list |
| POST | `/api/import/database` | Restore library from an exported YAML file |
| GET | `/api/export/database` | Export full library to YAML |

**Path import request:**
```
POST /api/import/text
Content-Type: text/plain

/data/media/tv/Breaking Bad
/data/media/anime/Attack on Titan
```

**Database export:**
```bash
curl http://localhost:8192/api/export/database -o backup.yaml
```

---

## RSS

Jidou models a YaRSS2 config as **feeds** (the RSS source URL, e.g. a Nyaa or tracker feed) and **subscriptions** (a filtered link between a feed and a show). Both are separate resources with independent CRUD.

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/rss/feeds` | List RSS feeds |
| POST | `/api/rss/feeds` | Create a feed |
| PATCH | `/api/rss/feeds/{id}` | Update a feed |
| DELETE | `/api/rss/feeds/{id}` | Delete a feed |
| GET | `/api/rss/feeds/{id}/entries` | Fetch the feed URL server-side (read-only, nothing persisted) and return its current entries grouped by parsed show name. Each group has `parsed_name`, `entry_count`, season/episode min/max, `sample_titles`, `library_show` (exact title/alias match, or null) and `existing_subscription_id` (a subscription on this feed linked to that show, or null). Top-level fields: `feed_id`, `total_entries`, `truncated` (more than 200 entries), `malformed` (feed XML was not well-formed; entries may be incomplete), `cached`. Cached for 5 minutes; `?refresh=true` bypasses the cache. 404 unknown feed, 502 unreachable / not a feed / over 5 MiB / blocked target, 504 timed out. |
| POST | `/api/rss/feeds/{id}/suggest-regex` | LLM regex suggestion for a feed group that has no subscription yet. Body: `parsed_name` (the group key from the entries response), optional `show_title` (the library/TMDB title picked) and `previous` (earlier suggestions, max 5). The server re-reads the group's real release titles from the feed (cache-first) and shows them to the model, so the pattern follows how the feed actually spells the show. Returns `regex_include`, `regex_exclude`, `model`, `cached` plus `match` (`matched_titles`, `unmatched_titles`, `total`) for the suggested filter over the group's current titles. 404 unknown feed or group no longer in the feed, 422 LLM not configured, 502/504 feed fetch failed, 503 LLM call failed. |
| POST | `/api/rss/feeds/{id}/test-regex` | LLM-free preview of a hand-edited filter against a feed group's current titles. Body: `parsed_name`, `regex_include`, `regex_exclude` (each max 512 chars; an empty include selects nothing, as in YaRSS2, and an empty exclude excludes nothing), `regex_include_ignorecase`, `regex_exclude_ignorecase` (default true). Returns `matched_titles`, `unmatched_titles`, `total`. Matching mirrors YaRSS2's own filter (`re.search` of the include, then drop on an exclude match); it does not model YaRSS2's `last_match` timestamp skip, so it reports which titles the filter selects, not which would download on the next run. 404 / 422 (invalid regex) / 502 / 504. |
| POST | `/api/rss/feeds/{id}/add-show` | Add a show and its subscription from a feed group in one step. Body: `parsed_name` (group key; taught as a show alias), exactly one of `show_id` (library show) or `show` (a TMDB result to add), optional `name`, `regex_include`, `regex_exclude`, `regex_include_ignorecase`, `regex_exclude_ignorecase`, `enabled` (sets both `active` and `enabled_in_config`, default false) and `dry_run`. Resolves or creates the show, then creates the subscription — or links an unlinked stub left by an RSS import instead of duplicating it. Idempotent: a subscription already linking the show to this feed is returned unchanged and its filter is never overwritten. Download locations stay unset so Publish falls back to the feed defaults; nothing is published to YaRSS2. Returns `show`, `show_created`, `subscription`, `subscription_created`, `adopted_stub`, `alias_added`, `dry_run`. 404 unknown feed or `show_id`, 422 invalid body. |
| GET | `/api/rss/subscriptions` | List subscriptions, with optional filters |
| POST | `/api/rss/subscriptions` | Create a subscription (feed + show + optional include/exclude regex) |
| GET | `/api/rss/subscriptions/{id}` | Get a single subscription |
| PATCH | `/api/rss/subscriptions/{id}` | Update a subscription |
| PATCH | `/api/rss/subscriptions/bulk` | Apply active-flag changes to multiple subscriptions in one transaction |
| DELETE | `/api/rss/subscriptions/{id}` | Delete a subscription |
| GET | `/api/rss/subscriptions/recommendations` | Health-check recommendations (e.g. stale/unlinked subscriptions) |
| POST | `/api/rss/subscriptions/recommendations/sync` | Refresh TMDB metadata for the shows behind the current recommendations; `bypass_cache=true` fetches live. Returns `shows_checked`, `shows_updated` and `shows_failed` |
| POST | `/api/rss/subscriptions/{id}/suggest-regex` | LLM-assisted include/exclude regex suggestion; optional body `{"feed_id", "previous"}`: `feed_id` picks the feed whose include samples steer the prompt (defaults to the saved feed; `null` = no feed), and a feed's non-empty `regex_exclude_hint` is returned verbatim as `regex_exclude`; non-empty `previous` (up to 5 earlier `regex_include` values) bypasses the LLM cache, tells the model not to repeat them, and retries once on a duplicate |
| GET | `/api/rss/subscriptions/{id}/preview` | Preview the YaRSS2 dict Jidou would publish for one subscription |
| GET | `/api/rss/download` | Compose and download the current DB state as a YaRSS2 config file |
| GET | `/api/rss/diff` | Unified diff between the current DB-composed config and the last stored snapshot |
| GET | `/api/rss/snapshots` | List recent published config snapshots, most recent first |
| GET | `/api/rss/snapshots/{id}` | Get one snapshot including its full raw content |
| POST | `/api/rss/import` | Background task: download the remote YaRSS2 config and reconcile it into the DB |
| POST | `/api/rss/publish` | Background task: compose the DB state and upload it to the remote YaRSS2 config (optionally stopping/restarting Deluge around the upload) |

---

## Images

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/images/{size}/{filename}` | Serve a cached TMDB poster/backdrop, fetching and caching to disk on first request |

`size` is one of `w92`, `w185`, `w300`, `w500`, `w780`, `w1280`. This route is registered **without** `X-API-Key` — plain `<img src>` tags can't send custom headers, and the images aren't sensitive data. Rate-limited independently from TMDB metadata calls via `IMAGE_RATE_LIMIT_PER_SECOND`.

Feed fetches (`GET /api/rss/feeds/{id}/entries`) are likewise rate-limited independently via `FEED_RATE_LIMIT_PER_SECOND`.

---

## WebSocket

```
ws://localhost:8192/ws
```

The WebSocket connection receives progress events for all running tasks. Each message is a JSON object:

```json
{
  "task_id": 42,
  "task_type": "sync",
  "status": "running",
  "progress_current": 12,
  "progress_total": 50,
  "progress_message": "Matching: show.s01e03.mkv",
  "event_log": [...]
}
```

The frontend connects automatically on page load and reconnects with exponential backoff on disconnection.
