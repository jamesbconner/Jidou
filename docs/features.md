# Features

What Jidou does and how to use each capability.

---

## Show library

Jidou maintains a local library of TV shows and anime linked to [TMDB](https://www.themoviedb.org/). Each show stores its TMDB metadata, a local filesystem path, a content type, and the full episode list.

**Adding a show:**
- Go to **Shows → Add Show** and search by title. Click a poster to open a detail modal (overview, rating, year) and confirm it's the right match before adding.
- Or browse **Trending** for currently popular titles, or add directly from [Discover](#discover).
- Full TMDB details (genres, external IDs, episode groups) are fetched on creation — not just the sparse fields shown in a search result card — and episodes are synced automatically.

The Shows page remembers your sort order and filter selections (content type, status, genre, language, upcoming, minimum rating) across navigation, not just page reloads.

**Content type inference:**
New shows are classified as `tv`, `anime`, or `movie` using TMDB genre and language metadata. The inferred type controls which local path the routed files land in. You can override it from the Show Detail page.

**Syncing episodes:**
Use **Sync Episodes** on the Show Detail page (or `POST /api/shows/{id}/sync-episodes`) to pull the latest episode data from TMDB. Useful when a show has aired new episodes since you added it.

Show metadata (status, next/last episode, ratings) is also refreshed automatically: a daily job (04:00 UTC and 10 shows per run by default, enabled by default, requires the `jidou-beat` service; all three are editable under **Settings → Services → Schedules**) re-fetches TMDB details for the stalest or most suspect shows, so a show that ended or was renewed after you added it is picked up without a manual sync. Use **Refresh Metadata** on the Show Detail page (or `POST /api/shows/{id}/refresh-metadata`) to refresh one show on demand. The page's metadata line shows the TMDB status (for example "Returning Series" or "Ended"). See [Scheduled tasks](setup.md#scheduled-tasks).

![Show Detail page](screenshots/show-details-page.png)

**Show rematch:**
If a show was linked to the wrong TMDB entry, use **Rematch Show** to re-link it. All episode data is replaced; existing file tracking is preserved where episode numbers align, and orphaned records are created for episodes that no longer exist.

**Alternate episode groupings:** Some shows have more than one TMDB numbering scheme — e.g. a combined-episode broadcast order alongside the standard season/episode split. Use **Use Alternate Grouping** (or **Change Episode Grouping**, once one is active) on the Show Detail page to list the groupings TMDB offers (`GET /api/shows/{id}/episode-groups`) and switch to one (`POST /api/shows/{id}/episode-groups/{group_id}/apply`). Applying a grouping replaces the show's entire episode list; previously tracked episodes with no equivalent in the new grouping become orphaned tracking records (see [Data Quality](#data-quality)) instead of silently losing their tracked file/watched state. Not available for movies.

**Poster selection:** Use **Change Poster** on the Show Detail page to pick, independently, which TMDB poster (English or textless) is used on the Shows-page grid card versus the Show Details header. The choice is stored separately from TMDB's own `poster_path` so a later metadata resync never silently overwrites it. All poster and backdrop images load through Jidou's own image cache (see [Image caching](#image-caching)) rather than hotlinking `image.tmdb.org`.

![Poster picker modal](screenshots/poster-picker-modal.png)

![Shows library grid](screenshots/shows-library-grid.png)

---

## SFTP scanning

Jidou scans one or more remote SFTP directories for new media files and creates records for anything it hasn't seen before. Scanning is read-only — no files are moved or deleted on the remote server.

Scanning only lists the top level of each configured remote path directly; a full recursive listing only happens once per directory, the first time that directory is seen (see [Architecture](architecture.md#sftp-scan-design--shallow-listing-plus-lazy-deep-walk)). A first scan after adding a new remote path or after the one-time seed baseline walks every existing directory once; every scan after that is fast, since previously-seen directories are skipped without any SFTP round trip. If your source directories are ever appended to after being fully populated (uncommon for seedbox/torrent-client downloads, but possible for a manually-managed share), new files added to an already-scanned directory will not be picked up — scan that directory explicitly via a fresh remote path, or re-run the seed baseline.

**Configuration:** Set `SFTP_HOST`, `SFTP_USERNAME`, `SFTP_PASSWORD` (or `SFTP_KEY_FILE`), and `SFTP_REMOTE_PATHS` in `.env`.

**Triggering a scan:**
- Tasks page → **Scan**, or
- `POST /api/tasks/trigger` with `{"task_type": "scan"}`

Files discovered by the scan appear on the Files page with status `discovered`.

---

## File downloading

The download task transfers `discovered` (and `error`) files from the remote SFTP server to the local staging path (`LOCAL_STAGING_PATH`).

**Triggering a download:**
- Tasks page → **Download**, or
- `POST /api/tasks/trigger` with `{"task_type": "download"}`

Downloads are parallelised across `SFTP_MAX_WORKERS` threads (default 8). Progress is streamed to the browser in real time via WebSocket.

---

## Episode matching

After a file is downloaded to staging, the match task attempts to link it to the correct show and episode. Two strategies are used in order:

1. **Heuristic** — regex extraction of `S01E02` or `1x02` patterns from the filename, cross-referenced against show titles and aliases in the database.
2. **LLM** — if the heuristic fails or returns ambiguous results, the file is sent to the configured LLM provider with the show title, filename, and episode list.

If both fail, the file is marked `unmatched` for manual review.

**Matching by folder:** when a file's own name does not identify a show (for example `05.mkv`, or a name the parser reads as `Episode`), Jidou looks at the one folder the file sits in, below the SFTP scan root (never the root itself or anything above it, so a file sitting directly in the root is not folder-matched). A folder counts only when its name exactly equals the title or an alias of a show already in your library (no fuzzy matching, and nothing is created). `Show Name/Season 2/05.mkv` therefore matches `Show Name`, and the `Season 2` folder supplies the season when the filename has none (`S02` and `Specials` folders work too). A filename that already names a show always wins over its folder, files the LLM is unsure about (below the confidence threshold) are still flagged rather than folder-matched, and the Files log says when a match came from a folder. The folder name is not saved as an alias by the parse stage; resolving a file by hand can save it (see below).

If the show is found but the file's episode is not in the database yet (typically a brand-new season), Jidou refreshes that show's episodes from TMDB once per run and retries. If the episode is still missing, the file is left `unmatched`, with the show already linked, instead of being moved into the show's root folder.

**Manual match:** Use the **Resolve** button on the Files page to pick the correct show manually. Shows already in your library (matched by title, alias, system name, or folder name) are listed first and reuse their existing folder; a TMDB result whose show is already tracked is assigned to that existing show and folder instead of deriving a new folder name from the TMDB title. The file's parsed name is also saved as an alias of the chosen show, so later files with the same name match it automatically.

**Resolve several files at once:** when other unmatched files share the same parsed name (for example a whole season downloaded together), the dialog offers to assign the chosen show to all of them in one step. The offer is checked by default, shows the count, and lets you review the list and uncheck individual files. Files are assigned one at a time, and if any cannot be assigned the dialog stays open and lists them with the reason; they remain unmatched and can be resolved again. Only files with exactly the same parsed name (ignoring case and surrounding spaces) are ever offered together. A file with **no** parsed name is grouped by its folder instead: the dialog offers the other unmatched files with no parsed name that sit in the same folder (the same one folder that matching by folder uses; `Show/Season 1` and `Show/Season 2` count as one folder, files in different folders are never mixed). An unchecked **Remember the folder “…” for this show** option saves the folder name as an alias of the chosen show (skipped when it equals the show's title), so the next files from that folder match it automatically; leave it off for a catch-all folder such as `Complete`. The search box in the dialog is always visible; type at least two characters to search TMDB by title, or use **search by TMDB ID**.

**Season names (arc titles):** Some releases name a later season by its arc instead of a number, for example `[Group] Example Show - Example Arc-hen - 01 (1080p).mkv` for Season 2. Open the show's **Manage Aliases** modal and add the arc under **Season names** with its season number (`example arc-hen` → 2); those files then match and route to that season. A file named `<show> - <name> - 01` whose name has no season set is left unmatched with a message naming it, rather than being guessed as Season 1. A season name can also map to season `0`, or use **Action → Enable Specials** on the show's detail page (not shown for movies), to sync TMDB's Specials so `S00Exx` and "Omake Shorts"-style releases match and route to `Season 00`. Specials never count as missing and stay off the calendar and the watchlist's next-up.

![Files page Resolve modal](screenshots/files-resolve-modal.png)

**Fixing an already-matched file:** On the Show Detail episode list, **Fix Match**/**Fix Eps** and the per-episode rematch flow let you re-open matching for a file that landed on the wrong show or episode without waiting for a full re-scan — this covers both download-backed files (`begin-rematch`, **Fix Match**) and path-imported episodes with no backing file (`assign-import`, **Fix Eps** — the only option for import-tracked episodes, since `begin-rematch` requires a `DownloadedFile` to operate on).

**Your corrections are kept.** A file you unlink (**Clear assignment**, clearing an episode's tracking, or replacing its file) or assign by hand is not re-matched by later Parse or Sync runs. To hand it back to automatic matching, use **Retry auto-match** on its row in the Files page, then run Parse. Clearing an import-tracked episode removes the placeholder record altogether, so **Scan Local Files** will propose that file again. Files cleared before version 0.5.5 carry no such mark and may be matched once more.

![Show Detail Fix Match / Fix Eps actions](screenshots/show-detail-fix-eps.png)

**Linking a file directly to an episode:** On an untracked episode row in the Show Detail episode list, use **Match File** instead of routing through bulk text-file import. Two modes: pick an existing file scoped to the show — any file not currently tracking another episode, in any non-transient status (`unmatched`, `routed`, `matched`, `error`; a file displaced when another one gets misrouted onto its slot keeps its prior status rather than resetting), and import-tracked filenames — or type a path Jidou hasn't seen yet — a content-type picker (mirroring **Edit Path**) builds the full container path from the show/season/filename portion you type, previews it, and validates the file exists on disk before linking (`POST /shows/{show_id}/episodes/{episode_id}/link-file`). Linking a path this way moves the file into the episode's `Season NN` folder if it isn't there already, without overwriting anything. If your account may not delete the original, the link still succeeds, the API log records the leftover, and a later scan lists it as a `conflict` until you remove it. A path Jidou had no record of is tracked with `tracked_source="import"`, the same as bulk path-import, so it participates in the same reassignment flow; a file Jidou already knew keeps its record and is tracked as matched.

**Scanning a show's own directory:** **Scan Local Files** on the Show Detail page walks the show's own local path on disk and runs every file it finds through the same matching pipeline bulk path-import uses — useful for picking up stragglers a prior import missed, or an existing library that predates Jidou. It links nothing by itself (a file whose episode is not stored yet triggers a TMDB refresh of the show): results are shown as `matched` (untracked episode, ready to confirm), `unmatched` (no episode resolved), or `conflict` (the proposed episode is already tracked by a different file), with an editable per-row episode picker and a bulk **Confirm All Matched** action. A season named by a folder (`Season 2`, `S2`, `Specials`) or by the filename is respected, here and by **Parse** for downloaded files (where the filename wins over a season name, and a season name over the folder): a file is left `unmatched` rather than proposed for an episode of another season, except under `Season 1` (see [Declared seasons](matching-pipeline.md#declared-seasons)). Files already linked to an episode, ignored, or still being processed are skipped. A file Jidou knows about but that has no episode (cleared, or never matched) is listed and marked **known file, not linked**, or **you changed this file by hand**; the latter has no episode preselected, so **Confirm All Matched** leaves it out. Linking from this dialog, including **Confirm All Matched**, moves files into their season folders as described above. If a filename or the show's own directory name contains a legacy Latin-1/cp1252 byte instead of proper UTF-8 — common in libraries authored by older Windows/NAS tooling — Jidou recovers the actual accented character for display and still links the file correctly; see [Matching Pipeline](matching-pipeline.md#filenames-and-directory-names-with-non-utf-8-bytes).

**Where Jidou will look:** media is only read, listed or moved inside `LOCAL_TV_PATH`, `LOCAL_ANIME_PATH` and `LOCAL_MOVIE_PATH`, plus `LOCAL_STAGING_PATH` for downloads awaiting routing. A show folder outside the libraries is rejected, and a symlink leading out of them is not followed.

The same scan also reconciles a `missing` status: if a tracked file's on-disk path no longer exists (renamed/moved/deleted outside the app), it's flagged `missing` so it stops showing up as a candidate in "Pick existing file" pickers, and automatically restored to its prior status if the file reappears at the same path on a later scan. The **Match File** picker also calls `POST /api/files/verify-paths` on open, so a vanished file drops out of the candidate list immediately rather than waiting for the next scan. Nothing is changed if the show's folder cannot be reached (an unmounted share, for example), and episode tracking is never cleared. A file that reappears in the library goes back to `routed`. A missing file does not block its replacement, which can be confirmed without replace.

![Scan Local Files modal](screenshots/scan-local-files-modal.png)

**Linking a movie's file:** Movies work the same way but through **Scan Local Files** on the movie's Show Detail page, non-recursively (movies typically share one flat root — see [File routing](#file-routing)), excluding files already linked to *any* movie so already-tracked siblings in the same root never show up as false candidates. **Fix Match** on an already-linked movie file opens the same modal in a replace mode — pick or type the correct on-disk file and it swaps the link, instead of the show-reassignment flow `RematchModal` uses for episodes.

**Re-running the match:**
- Tasks page → **Match**, or
- `POST /api/tasks/trigger` with `{"task_type": "match"}`

Only `downloaded` and `unmatched` files are processed, and `unmatched` files you unlinked or assigned by hand are skipped.

---

## File routing

Routing moves a `matched` file from the staging area to its final library path, organised by content type and season:

```
LOCAL_TV_PATH/Show Name/Season 01/filename.mkv
LOCAL_ANIME_PATH/Show Name/Season 01/filename.mkv
LOCAL_MOVIE_PATH/filename.mkv
```

Movies route flat into the shared `LOCAL_MOVIE_PATH` root by default, not a per-title subfolder — a movie that still needs its own folder can get one via an explicit `local_path` override on the Show Detail page.

**Triggering routing:**
- Tasks page → **Route**, or
- `POST /api/tasks/trigger` with `{"task_type": "route"}`

All `matched` files are processed. After routing, the file status becomes `routed` and the episode's `file_tracked` flag is set.

---

## Excluding non-media files from matching

Some SFTP sources mix genuinely non-TV/movie files into otherwise normal downloads — documentaries, theatre recordings, workout videos. These still need to be discovered and downloaded (so they're never mistaken for new content and re-fetched), but should never enter parse/match/route.

- **Configured noscan paths** — set `SFTP_NOSCAN_PATHS` in `.env` to one or more remote paths (parallel to `SFTP_REMOTE_PATHS`). Files under a noscan path are tagged at discovery time and routed straight to a terminal `ignored` status once downloaded, instead of `downloaded`.
- **Manual ignore** — for a stray file a noscan path didn't catch, use the **Ignore** action on the Files page (or `POST /api/files/{id}/ignore`) on any `unmatched` or `error` file. The record is kept, not deleted, so the file is never re-downloaded.
- **Ignored files are hidden by default** under "All statuses" on the Files page — switch on **Show ignored** to bring them back. The Files page also has **Per Page** / **Max Records** controls matching the Tasks page, and persists status/pagination/filter choices to `localStorage` the way the Shows page does.

---

## Full sync pipeline

The `sync` task runs scan → download → match → route in sequence as a single pipeline. Use it for unattended automation.

```bash
POST /api/tasks/trigger
{"task_type": "sync"}
```

All tasks support a `dry_run` flag:
```bash
{"task_type": "sync", "dry_run": true}
```
Dry run performs all validation and planning but does not move any files or write episode tracking data.

---

## Path import

Import an existing local media directory into Jidou without re-downloading anything. The import task reads a directory tree, matches each file to a TMDB show and episode, and creates records as if the files had been routed normally.

**Import from the UI:** Go to **Data → Import → Path Import** and paste the root path.

**Import via API:**
```bash
POST /api/import/text
Content-Type: text/plain

/data/media/tv/Breaking Bad
/data/media/anime/Attack on Titan
```

---

## Watchlist

Track your viewing status for each show independently of the file library.

| Status | Description |
|--------|-------------|
| `planned` | Intend to watch |
| `watching` | Currently watching |
| `completed` | Finished |
| `on_hold` | Paused |
| `dropped` | Abandoned |

![Watchlist page](screenshots/watchlist-page.png)

Shows can be added to the watchlist from the Show Detail page — a color-coded Add/Remove toggle sits inline in the metadata line, alongside a "Queue #N" pill and a status pill (each opens a dropdown to change position/status without leaving the page). The Watchlist page supports drag-to-reorder for prioritising your queue. Clicking a row (rather than its title link, status select, or Remove button) opens a quick-look preview modal with the show's poster, overview, rating, and next unwatched episode, without navigating away from the list.

![Watchlist drag-to-reorder](screenshots/watchlist-drag-reorder.png)

---

## Watched tracking

Track which episodes you've actually watched, independently of file tracking and the watchlist status above — `file_tracked` means "Jidou has the file," `watched` means "you've seen it."

**Per-episode:** Each episode row on the Show Detail page has a toggle switch to the left of the episode name (`POST`/`DELETE /shows/{show_id}/episodes/{episode_id}/watched`).

**Bulk marking:** A matching toggle sits to the left of each season header — flipping it marks (or unmarks) every episode in that season in one request. A **Mark Watched**/**Mark Unwatched** button next to **Add To Watchlist** does the same for the whole show. Both go through the same bulk endpoint (`POST`/`DELETE /shows/{show_id}/episodes/watched`, optionally scoped with `season_number`).

**Progress display:** A progress bar sits under the show overview on the Show Detail page (`N / total watched`), and the Shows-page grid card shows the same progress as a thin bar along the bottom of the poster.

![Show Detail watched toggles and progress bar](screenshots/show-detail-watched.png)

---

## Discover

The **Discover** page (nav bar, between Shows and Files) surfaces shows and movies not yet in your library: `GET /api/shows/tmdb/discover` seeds recommendations from your most recently updated `watching`/`completed` watchlist shows, dedupes them, and fills out the feed with trending TV/movies when seeded results are thin — or falls back to plain trending if your watchlist has no watching/completed entries at all. Each card shows which watchlist shows it was recommended because of (`seeded_from`), and clicking a card opens a detail modal with the overview, rating, and a "View on TMDB" link. The same detail modal (reused for the Search Shows TMDB tab, see [Show library](#show-library)) has its own **Add** action, so you don't need to close it and use the underlying card's button.

**Add + Watchlist:** one click on a Discover card (or its detail modal) creates the show and adds it to your watchlist (plus an RSS stub, if RSS is configured) in one step.

The feed is cached 24h and keyed to your current watchlist seed set, so adding/removing a watching show invalidates the cache immediately rather than waiting out the TTL.

![Discover page](screenshots/discover-page.png)

### Similar Titles

Each show's detail page can show a **Similar Titles** carousel: `GET /api/shows/{id}/similar` merges TMDB's `/recommendations` and `/similar` for the show, dedupes them, and drops the show itself. Titles already in your library link straight to their detail page; the rest carry the same one-click **Add + Watchlist** action as Discover. The assembled list is cached 24h.

Three toggles in **Settings → Features → Show Detail** control it: turn the carousel on/off, set how many titles to show (1–40), and choose whether to include titles not yet in your library. With "include titles not in your library" off, the carousel is limited to shows you already track.

---

## RSS feed integration

Jidou can two-way sync with a Deluge-compatible RSS feed config (YaRSS2 format): **feeds** are the RSS source URLs, **subscriptions** link a feed to a show with optional include/exclude regex filters.

- **Import** (`rss_import` task) — downloads the remote YaRSS2 config and reconciles it into Jidou's database: existing subscriptions are fuzzy-linked to shows, unmatched entries become inactive stubs you can link manually.
- **Publish** (`rss_publish` task) — composes Jidou's current subscription state back into a YaRSS2 config and uploads it. The **Publish to server** button asks for confirmation first. Optionally stops Deluge over SSH before the upload and restarts it after, with configurable delays, so the client never reads a half-written config.
- The **Subscriptions** table shows three things per row. **Key** is the entry number in the server's YaRSS2 config; a subscription Jidou has not published yet has no key and shows **not published** (an RSS "stub" internally). **In config** is the switch that includes the subscription when you Publish. **Downloader** is whether the downloader treats it as **live** or **paused**; an unpublished subscription that is switched into the config can be marked live and starts once it is published, and one that is not in the config shows **not in config**.
- The subscriptions can be filtered by name, config and active state, key, feed, and the linked show's TMDB **status** ("No status" covers unlinked subscriptions). Each row has **Refresh**, which refetches the linked show's metadata from TMDB (bypassing the cache), and a **Preview** button whose arrow opens **Edit** and, for a subscription that is not in the config, **Delete**.
- Every publish keeps a **snapshot** of the config it wrote, viewable from the RSS page for diffing against a previous publish.
- **Browse** (Feeds tab, per row) fetches the feed URL from the backend and lists its current entries grouped by the show name parsed from their titles, with season/episode ranges, an *In library* / *Subscribed* / *New* status per group, and a link to the library show when one matches. It is read-only: it reads the live feed and never touches the YaRSS2 config. Results are cached for 5 minutes; **Refresh** refetches. **Add…** on a group that is not yet subscribed opens an inline pane that adds its show to the library (or picks one already there) and creates the subscription in one step: pick the show, review the LLM-suggested filter — which was written from the feed's actual release titles, not just the catalogue title — see how many of the feed's current titles it selects, and optionally enable it. The feed's name for the show is saved as an alias, and an unlinked stub from an RSS import is linked rather than duplicated. Nothing is published until you use **Publish**.
- The **Recommendations** tab flags subscriptions worth reviewing (e.g. stale or unlinked). Recommendations rest on the stored show status, which can lag TMDB, so **Sync shows** refreshes the shows behind them (tick **Bypass cache** to fetch live). **Suggest regex** asks the configured LLM to draft an include/exclude filter from a show's title.

Configure feeds and subscriptions from the **RSS** page. The `RSS_CONFIG_REMOTE_PATH` env var controls where the generated config is written on the SFTP server. The Feeds table shows the remote key ID directly and set/unset checkmarks (full value on hover) for URL, default locations, and the exclude pattern, plus the regex include-sample count (e.g. `2/3`, sample names on hover; up to 3 sample name + hint pairs), so long paths/URLs don't clutter the table.

![RSS Subscriptions tab](screenshots/rss-subscriptions-tab.png)
![RSS Recommendations tab](screenshots/rss-recommendations-tab.png)
![Suggest regex](screenshots/rss-regex-suggest.png)

---

## Dashboard

The Dashboard is an optional page (toggle in Settings; `/dashboard`). From top to bottom it shows a [Needs attention](#dashboard-attention) panel, three headline metrics (shows in the library, episodes tracked, newly tracked), a pipeline-status donut, a file-ingestion chart for the last 30 days (its tooltip counts episodes), a single "Recently added" card holding three carousels, and the active tasks. The carousels — shows, movies, and episodes — each independently sortable (`tracked` vs. `release` date) and filterable by content type or genre (the Shows carousel excludes movies; the Movies carousel has its own dedicated `GET /api/dashboard/recent-movies` endpoint), and independently toggleable off from Settings if you don't want them. The app's default landing page is [Shows](#show-library).

![Dashboard Recently Added carousels](screenshots/dashboard-carousels.png)

### Dashboard attention

The Dashboard shows this as a **Needs attention** panel at the top of the page: one row per kind that has a problem, in a fixed order (files, shows, missing episodes, orphans, failed tasks, services, schedules), each with its count, a line of detail, and a link to the page that resolves it, already filtered (for example **Resolve in Files** opens Files on the unmatched or errored files, and **Check in Services** opens Settings > Services). The schedules row is dimmed as the lowest priority. When nothing needs attention the panel is a single **All clear** line with when the internal checks last ran; when every kind is switched off it is hidden. If the check itself fails the panel says **Couldn't check for issues** with a **Retry** button, never "All clear". It refreshes when the window regains focus and every 60 seconds.

`GET /api/admin/issues` reports what currently needs attention, one entry per kind. Each kind has its own switch under **Settings > Features > Dashboard attention**; a switched-off kind is returned as `null` and its queries are not run.

| Kind | Counts | On by default |
|---|---|---|
| Files | files that are unmatched or in an error state | yes |
| Shows | shows missing a local path, a content type or any episodes (the Data Quality checks) | yes |
| Missing episodes | episodes that have aired but have no file, for shows that track missing episodes; Specials are not counted. Same definition as the per-show missing count on the Shows page | yes |
| Orphaned records | tracking records left behind when a rematch could not carry them over | yes |
| Failed tasks | background tasks that failed in the last 7 days (cancelled tasks are not counted) | yes |
| Services | failing database, Redis, Celery worker or missing TMDB/SFTP configuration; checked at most once a minute, and never by contacting TMDB, SFTP or the LLM | yes |
| Schedules | sync, RSS import or metadata refresh switched off | **no** — running without a schedule is a normal setup, and an always-on warning would stop "all clear" from ever showing |

---

## Airing calendar

An optional calendar page (toggle in Settings) showing episodes airing in a date range across your whole library, each marked `tracked`, `missing`, or `upcoming` relative to today. The date range is configurable and persists per-browser: a **range** of 1, 3, 5, or 7 days, and an **anchor** — starting on today, centered on today, or (7-day range only) starting at the beginning of the calendar week, with Sunday or Monday as the week-start day.

**Sync missing:** A show sometimes shows `missing` in the calendar purely because TMDB moved an episode's air date after Jidou already stored the old one — the episode never actually aired. The **Sync missing** button (enabled whenever the visible range has at least one `missing` episode) re-fetches TMDB metadata for every affected show, bypassing the TMDB response cache so a schedule change is picked up immediately (`POST /api/shows/calendar/sync-missing`). Shows with **Ignore Missing Eps** set on Show Detail, or with no active, published RSS subscription, are skipped — neither is ever going to auto-download the episode, so there'd be nothing to correct. A result banner reports how many shows were synced, episodes updated, and (if any) failed. Season 0 (Specials) episodes are never counted as missing and never trigger a sync.

![Airing calendar page](screenshots/calendar-page.png)

---

## Settings

The **Settings** page is split into four tabs:
- **General** — read-only env-backed configuration, broken into discrete cards: Application (name, debug, API auth), Database, Redis, TMDB (API key status, base URL, rate limit, cache TTL), LLM (provider, model, host, cache TTL), SFTP (host, port, username, remote/noscan paths), Media Paths (host and container paths per content type), and Image Cache (backend, host path, expiration/retention).
- **Features** — grouped by the page each setting affects: **Show Detail** (the banner style — a browser-local preference — and [Similar Titles](#similar-titles): enable/disable the carousel, how many titles it shows (1–40), and whether it includes titles not yet in your library), **Dashboard** (whether adult-flagged content appears at all, enforced server-side rather than just hidden in the UI, plus the Recently Added Episodes/Movies carousels and their artwork), **Dashboard attention** (which kinds of problem [`GET /api/admin/issues`](api.md) reports; see [Dashboard attention](#dashboard-attention)), and **Optional Pages** (show/hide the Dashboard, Calendar, and Discover pages and their nav links).
- **Services** — connection tests and status for TMDB, SFTP, Redis, and the LLM provider, the TMDB response cache, and the sync/RSS import schedules.
- **Data** — text-file import, database export/import, the SFTP baseline (seed) task, and **Show Metadata Backfill**: a one-click trigger (dry-run supported) for the `backfill_show_metadata` task, which re-fetches full TMDB details for any show that's missing genre/external-ID data — see [Show library](#show-library).
- Config values on the General tab are read-only here (edit `.env` and restart to change them); the toggles on the Features tab are the only settings persisted to the database (`app_settings` table) and changeable at runtime.

![Settings page](screenshots/settings-page.png)

---

## One-time SFTP baseline (seed)

If you're onboarding an existing library where the remote SFTP directories already contain files you don't want re-downloaded, run the **seed** task once (from the Settings page) to mark every currently-visible remote file as `seeded` instead of `discovered` — it will never be picked up by a scan or download. Seeding also backfills the scan's directory-known markers (see [SFTP scanning](#sftp-scanning)) so the first real scan afterward doesn't re-walk the whole library.

---

## Export and import

Export your entire library to a portable YAML file:

```bash
GET /api/export/database
```

Restore from a backup:

```bash
POST /api/import/database
Content-Type: multipart/form-data
file=@jidou-backup.yaml
```

The export captures shows, episodes, file records, tracking state, watchlist entries, and RSS subscriptions.

![Settings Data tab](screenshots/settings-data-page.png)

---

## Data Quality

The **Data** tab on the Shows page surfaces issues that require human attention.

### Per-show checks

Each show card shows an amber badge when any check fails:

| Check | Condition |
|-------|-----------|
| Missing local path | `show.local_path` is null |
| Unset content type | `show.content_type` is null |
| No episodes synced | `episode_count == 0` (TV/anime only) |
| Orphaned records | Show has unresolved orphaned tracking records |

### Orphaned tracking records

When a show is rematched to a new TMDB entry, episodes from the old entry that had confirmed tracking data but have no equivalent in the new entry become **orphaned tracking records**.

Resolve them from the Data Quality tab by linking each orphan to the correct episode in the new episode list, or dismiss them if the old tracking data is no longer relevant.

![Data Quality tab](screenshots/data-quality-tab.png)

### Missing Episodes tab

A library-wide list of episodes with no tracked file, on its own tab (Shows page → **Data**). Filterable by content type, status, genre, language, minimum missing-episode count, and watchlist-only, with a **Clear filters** button; filter state persists independently from the Library tab's own filter bar. Season 0 (Specials) is never listed.

---

## Links to filtered views

A few pages open already filtered when given a query parameter, so a link (or a bookmark) can land on exactly the items you mean. The parameter is read once when the page opens; an unknown value is ignored and the page opens unfiltered.

| Page | Parameter | Values |
|------|-----------|--------|
| Files | `?status=` | any file status, for example `unmatched`, `error`, `routed` (overrides the saved status filter on first load; your other saved Files filters are kept) |
| Shows | `?tab=` | `library`, `data` (Data Quality), `missing` (Missing Episodes) |
| Tasks | `?status=` | `pending`, `running`, `completed`, `failed`, `cancelled` |
| Settings | `?tab=` | `general`, `features`, `services`, `data` |

The Tasks page has a **Filter by status** control (it combines with the type filter), and `GET /api/tasks` and `GET /api/tasks/count` accept the same `status` values.

## Real-time progress

Every background task streams progress to the browser via WebSocket. The Tasks page shows live progress bars, current file being processed, and a full per-item event log — every file or directory processed emits an event, success or failure, for every task type (scan, download, match, route, sync, import, backfill_show_metadata, refresh_show_metadata).

The Tasks page list has two independent size controls: **Per page** controls how many task cards are fetched per page; **Max records** caps the total number of tasks reachable across all pages combined (useful for keeping a long-running instance's task history browsable without paging through everything ever run).

A completed, failed, or cancelled task card has a **Delete** pill button (`DELETE /api/tasks/{id}`) to remove it from the list; a pending or running task must be cancelled first.

The WebSocket endpoint is `ws://host/ws` — the frontend connects automatically and reconnects with exponential backoff on disconnection.

---

## Image caching

Every poster and backdrop the UI shows loads through `GET /api/images/{size}/{filename}` — Jidou's own backend — rather than the frontend linking to `image.tmdb.org` directly. On a cache miss the backend fetches from TMDB, writes the bytes to disk, and serves from there on every subsequent request. This route is intentionally unauthenticated (a plain `<img src>` tag can't send `X-API-Key`, and the images themselves aren't sensitive).

Image fetches use their own rate limit (`IMAGE_RATE_LIMIT_PER_SECOND`, default 5/s), separate from the stricter TMDB metadata rate limit — `image.tmdb.org` is a different host, so poster loading no longer queues up behind an in-progress sync. A daily background task purges cached files past `IMAGE_CACHE_RETENTION_DAYS` (default 180); set `IMAGE_CACHE_EXPIRATION_ENABLED=false` to keep cached images indefinitely.

---

## API authentication

By default all API endpoints are open (suitable for isolated home network deployments). To enable authentication, set `JIDOU_API_KEY` in `.env`. All requests must then include:

```
X-API-Key: your_key
```

When using the Docker Compose stack, nginx injects this header automatically — the browser never needs to know the key. For direct API access (curl, scripts), include the header explicitly.

See [Setup](setup.md#api-authentication) for key generation instructions.
