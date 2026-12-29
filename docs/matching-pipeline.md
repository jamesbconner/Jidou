# Matching Pipeline

How Jidou decides what a media file *is* — show, season, episode, content type — and how that decision gets written to the database. This is a reference for the actual current behavior of the code, not an aspirational design; where the code has gaps or dead ends, they're called out explicitly rather than glossed over.

There are **two independent pipelines** that both end up creating/updating `Show`, `Episode`, and `DownloadedFile` rows. They decide *what triggers a match attempt* completely differently (filename-driven vs. directory-driven), but as of a later refactor they now share the core show/episode-resolution primitives — `find_show_by_name` and `resolve_episode` — rather than each having its own copy. Mixing the two pipelines up when debugging a specific file is still the most common source of confusion, since the fallback logic *layered on top* of those shared primitives (see each pipeline's episode-resolution section below) still differs a lot.

There's also a third, narrower entry point — [show-scoped scanning](#show-scoped-scan-scan-local-files--episode-matching-without-a-full-pipeline) — which reuses Pipeline B's episode-matching logic directly but skips show *resolution* entirely, since it always operates on an already-known show. It's not a third full pipeline for that reason.

| | SFTP pipeline | Path-list import |
|---|---|---|
| Entry point | Scan → Download → Match → Route tasks | Single `import` task |
| Input | Live SFTP directory listing | A text file of already-in-place absolute paths |
| Show name source | Extracted from the **filename** by LLM/regex | Primarily **directory structure**; each file's own extracted name is cross-checked against it, and a confirmed disagreement resolves that file against its own show instead |
| Files table role | Full lifecycle (`discovered` → ... → `routed`) | Display-only synthetic row, already `routed` |
| Orchestrators | `ScanOrchestrator`, `ParseOrchestrator`, `RouteOrchestrator` | `PathImportOrchestrator` |
| Code | `src/jidou/orchestrators/{scan,parse,route}_orchestrator.py` | `src/jidou/orchestrators/path_import_orchestrator.py`, `src/jidou/services/path_parser.py` |
| Shared code | `services/filename_parser.py` (regex heuristics + LLM filename parsing), `services/show_lookup.py` (`find_show_by_name`), `services/episode_lookup.py` (`resolve_episode`), `services/episode_file_matching.py` (`match_entry_to_episode`, extracted from Pipeline B's episode resolution and also used by show-scoped scanning) — all used by both pipelines | (same) |

---

## Overview

Four ways lead to a file being linked to an episode, through two matchers with different rules. When a link looks wrong, first find which one made it (see [Tracing why a file is linked](troubleshooting.md#tracing-why-a-file-is-linked-to-an-episode)). The numbers in brackets on the diagrams refer to [Known gaps](#known-gaps-and-divergences).

```mermaid
flowchart TD
    sync["Sync / Match task"] --> parse["Parse matcher"]
    scan["Scan Local Files"] --> scanm["Path matcher"]
    imp["Path import"] --> impm["Path matcher (same code)"]
    man["Manual actions: Resolve, Match, Fix Eps"] --> you["You choose the show or episode"]
    parse --> route["Route moves the file"]
    route --> linked[("file.episode_id set, episode tracked 'match'")]
    you --> linked
    you -. "held file, or Fix Eps" .-> route
    scanm --> confirm{"You click Link or Confirm All?"}
    confirm -- yes --> link["link-file moves the file"]
    link -- "known file" --> linked
    link -- "new file" --> synth[("synthetic-import row, episode tracked 'import'")]
    impm -- "writes at once" --> synth
```

---

## Pipeline A — SFTP scan → download → match → route

### 1. Scan (`ScanOrchestrator`)

Lists every configured remote path recursively via `SFTPService`, filtered by `src/jidou/services/file_filters.py`:

- **`is_valid_media_file`** — allowlist of 12 extensions: `.mkv .mp4 .avi .mov .wmv .m4v .flv .ts .m2ts .iso .av1 .ogm`. Rejects anything whose lower-cased name contains `sample`, `screens`, `thumbs.db`, or `.ds_store`.
- **`is_valid_directory`** — same keyword exclusion, applied to directory names to decide whether to recurse at all.
- **`is_recently_modified`** — files modified within the last 60 seconds are skipped (still uploading).

No show/episode decisions happen here. Each surviving file becomes a `DownloadedFile` row: `show_id=NULL`, `episode_id=NULL`, `status=DISCOVERED`. Deduplication is on `remote_path` alone — an already-tracked file (any status) is skipped outright, so a file that was manually reset or errored keeps its history rather than being rediscovered as new.

### 2. Download

Plain SFTP transfer, `DISCOVERED → DOWNLOADING → DOWNLOADED`. No filename decisions made here.

### 3. Match (`ParseOrchestrator`) — where show/season/episode get decided

This is the real decision-making stage for this pipeline. Runs against every `DOWNLOADED` file, one at a time. The extraction itself (stages 1a/1b below) lives in the shared `src/jidou/services/filename_parser.py` module — `ParseOrchestrator` calls `parse_filename(filename, llm)` and gets back a `FilenameParseResult` dataclass (`show_name`, `season`, `episode`, `crc32`, `content_type`, `confidence`, `llm_ok`); everything after that (the confidence gate, DB lookups, alias handling, `local_path` resolution) is `ParseOrchestrator`'s own logic.

**Stage 1a — regex anchor (`heuristic_se`).** Two fast, narrow patterns run first purely to produce a grounding hint for the LLM:
```
[Ss](\d{1,2})[Ee](\d{1,3})        # S01E02
(?<!\d)(\d{1,2})[xX](\d{1,3})(?!\d)   # 01x02
```
This result is *not* authoritative on its own — it's passed into the LLM prompt as `Regex anchor detected: season=X episode=Y` so the model has a structural signal to confirm or override rather than re-deriving it from scratch. `ParseOrchestrator.run()` also calls this directly (independent of `parse_filename`) to use as a final fallback if the LLM's own season/episode come back null.

**Stage 1b — LLM full parse (`parse_filename`).** If an LLM is configured and available, the *entire* raw filename is sent to it with the system prompt in `src/jidou/services/prompts/parse_filename.txt` (this is the long, detailed prompt — 9 numbered rule sections plus worked examples — not a trimmed-down one). It extracts, in one call:
- `show_name` — with explicit rules for where the title ends and metadata begins (hyphens as separators vs. part-of-title, honorifics like `-san`/`-kun` never treated as separators, parenthetical alternate titles kept, parenthetical pure-metadata dropped).
- `season` / `episode` — season only ever set on an explicit marker (`S02`, `Season 2`, `2nd Season`); a bare number is never inferred as a season.
- `crc32` — exactly 8 uppercase hex chars in a trailing bracket, else `null`.
- `content_type` — `"anime"` / `"tv"` / `"movie"` / `null`.
- `confidence` — starts at 1.0, penalized for missing season (−0.1), inferred (unmarked) episode (−0.15 to −0.25), version suffixes (−0.1), or null episode (−0.8).
- `reasoning` — one or two sentences, logged at debug level.

If the LLM is unavailable, returns no response, or returns unparseable JSON, this falls back to **`_heuristic_parse`**: seven ordered regex patterns (`_HEURISTIC_PATTERNS`, most- to least-specific — `"2nd Season 04"` style, `S01E02`, `S01 02`, `E02`, end-anchored bare number, mid-string bare number with optional `v2` suffix, then a leading-space `S01E02` variant). A heuristic match gets a flat `confidence=0.6`; no match at all gets `0.1` and the whole cleaned filename becomes the `show_name` guess. Heuristic results always set `content_type=null` — that field is LLM-only. `FilenameParseResult.llm_ok` is `False` whenever this fallback fired, `True` only for a genuine LLM response — path-import's per-file confirmation (see Pipeline B) relies on this flag directly.

```mermaid
flowchart TD
    start["downloaded, or unmatched and not set by hand"] --> read["Read show, season, episode from the FILENAME (LLM, else regex) (2)"]
    read --> conf{"LLM read it, not a movie, confidence below 0.7?"}
    conf -- yes --> u1["UNMATCHED"]
    conf -- no --> name{"Show found by alias, season name or title?"}
    name -- no --> folder{"Parent folder exactly names a show?"}
    folder -- no --> u2["UNMATCHED"]
    name -- yes --> arc{"No season, and an arc label with no season set?"}
    arc -- yes --> u3["UNMATCHED: add a Season name"]
    arc -- no --> season["Season: filename, else season name, else season folder"]
    folder -- yes --> season
    season --> find["Find the episode (next diagram)"]
```

**Which files.** Parse takes every `downloaded` file, and every `unmatched` file whose `matched_by` is not `manual`. Unlinking a file (`services/episode_tracking.detach_file_from_episode`, or `PATCH` with a null episode), reassigning it and resolving its orphan all set `manual`. `POST /api/files/{id}/match` with an empty body resets the file to `downloaded`.

**Stage 2 — confidence gate.** Only applies when the LLM actually ran (`llm_ok=True`) and the result isn't a movie (movies legitimately have `episode=null`, which would otherwise trigger the same penalty as a genuinely low-confidence parse). If `confidence < 0.7`, the file is set to `UNMATCHED` with an explanatory `error_message` and the pipeline moves on — no show/episode lookup is even attempted. Heuristic-only results skip this gate entirely and always proceed to lookup, regardless of their fixed 0.6/0.1 confidence.

**Stage 3 — show lookup (`_find_show`).** Thin wrapper around the shared `services/show_lookup.find_show_by_name(session, name, fuzzy=True)`, also used by Pipeline B (see below):
1. `show.aliases` (GIN-indexed JSONB array) contains the case-folded parsed name — exact containment, not substring. The same query also matches a key of `show.season_aliases` (see Stage 3b), so a season name finds its show without being copied into `aliases`.
2. `fuzzy=True` here → case-insensitive `ILIKE '%name%'` against `show.title` (with `%`/`_`/`\` escaped so a parsed name containing those doesn't act as a wildcard).
3. Still nothing and the name contains `" - "` → each prefix before a `" - "` is looked up exactly (alias, then exact title — never a substring), and its show is returned only if the rest of the name is one of that show's season names. This is how a season name stored as just the arc title (`example arc-hen`) finds `Example Show - Example Arc-hen`.

**Stage 3b — season names (`alias_handling.season_for_name` / `unmapped_arc_label`).** Only when the parsed season is `None`. Some releases name a later season by an arc title instead of a number (`[Group] Example Show - Example Arc-hen - 01 (1080p)`), so the parser returns `show_name="Example Show - Example Arc-hen"`, `season=None`, `episode=1`. Without this step the absolute/Season-1 fallback below would link S01E01.
- If the full parsed name, or the label after a `"<show title or alias> - "` prefix, is a key of `show.season_aliases`, that season is used: `file.parsed_season` is set and the episode is resolved with `episode_file_matching.resolve_with_season` (direct `(season, episode)` lookup, then the `episode_group_map` remap for season > 1 — TMDB may number the arc as a continuation of an earlier season). If neither hits (after the Stage 4 refresh), the file is left `UNMATCHED` with the show linked and the season kept, for manual resolution.
- Otherwise, if the name is `"<show title or alias> - <label>"` (split on the literal `" - "`, so a hyphen inside a word like `Taki-hen` never counts) and is neither the show's own title nor a TMDB/LLM-generated alias, the file is set to `UNMATCHED` with an `error_message` naming the label and telling the user to add it under **Season names** in the show's aliases. This is a deliberate stop instead of a Season 1 guess.
- Season names are edited in the Manage Aliases modal (`PUT /api/shows/{id}/season-aliases`). The dry-run preview reports both outcomes.

**Stage 3c — folder fallback (`ParseOrchestrator._find_show_by_folder`, `services/folder_routing.folder_candidate`).** Only when the filename lookup (stage 3) found no show, whether the parsed name was blank or a junk name that resolved to nothing. Only one folder is tried: the file's parent folder below the scan root that contains it (`SFTP_REMOTE_PATHS`, longest match; a root of `/` contains everything, but the folders above the parent are still never tried). It goes through `find_show_by_exact_name`, a single query over title and `aliases` only (no fuzzy matching and no season-name keys, which another show's season name could otherwise use to hide the match), so a folder matches only when it equals a show's title or alias. Season folders (`Season N`, `SN`, `Specials`) are never candidates: when the parent is one, the folder just above it is the candidate and the season folder supplies the season when the parsed season is `None`. The match then goes through `_apply_match` with `show_name=None`, so no alias is written. The confidence gate runs before this stage, so a low-confidence LLM result is flagged, not folder-matched. The dry-run preview follows the same path. A manual match can teach this stage: `POST /files/{id}/match` with `remember_folder: true` adds the file's folder name as a user alias of the show (only for a file with no parsed name, and not when the folder equals the show's title), so later files from that folder are matched here.
- **Specials (season 0).** A season name can map to `0` (for example `omake shorts` → 0) so those releases resolve to `S00Exx`. The episode sync skips TMDB's season 0 by default, so the episode must exist before Parse can match it. A show syncs season 0 (`services/specials.wants_specials`) when its `sync_specials` flag is on (**Action → Enable Specials**, `PUT /api/shows/{id}/specials`) **or** any of its season names maps to `0`. Enabling the flag syncs immediately; a season name to `0` is picked up by Parse's refresh-on-miss. Disabling stops future syncs but keeps stored season 0 episodes. Specials are never counted as missing and never appear on the calendar, in calendar sync-missing, or as a watchlist "next up" episode. A show with an active episode group still excludes specials. If a `S00Exx` file's episode is missing on a show that has not opted in, the file's error message says to enable Specials.

**Season source.** The season comes from the filename, else from a season name on the show (stage 3b), else from a [season folder](#declared-seasons) between the SFTP scan root and the file (`services/folder_routing.folder_season`, which reads only the season folders directly above the file; movies ignore it). A folder season other than 1 also settles an arc name that has no season set.

**Stage 4 — episode lookup.** Calls `services/episode_file_matching.resolve_by_number`, the number lookup Pipeline B uses too:
1. `season` known → `(season_number, episode_number)`, then, for a season above 1, the show's `episode_group_map` remap.
2. `season` unknown, or step 1 missed → the number as an absolute one: `absolute_episode_number == episode` (see [Episode.absolute_episode_number](#episodeabsolute_episode_number-is-now-populated-via-tmdb-episode_groups)), then `season=1, episode_number=episode`. A hit outside the [declared season](#declared-seasons) is rejected. A filename stating season 2 or later is never read this way, so a not-yet-listed `S02E14` cannot become an old episode.

**Lookup order.**

```mermaid
flowchart TD
    start["Show, season (maybe none), episode number N"] --> s{"Season + N, then episode-group remap: a row?"}
    s -- miss --> r{"Refresh TMDB once per show, retry: a row?"}
    r -- miss --> a{"Filename says no season or 1: N as absolute a row? (4)"}
    a -- miss --> l{"LLM picks from the episode list, season allowed?"}
    l -- miss --> no["UNMATCHED, show kept; retried by the next Parse"]
    l -- movie --> mv["Movie: MATCHED, no episode"]
    s -- hit --> dup
    r -- hit --> dup
    a -- hit --> dup
    l -- hit --> dup
    dup["Episode already has a file? Flag duplicate, keep both"] --> ok["episode_id set, MATCHED"]
```

A season that came from a season name is stricter: only that season and its remap count. Parse records the matched episode's own numbers on the file.

**Stage 4b — refresh on a miss.** For a non-movie show, when the season and remap lookup finds nothing (before step 2, unless there is no season), Parse re-syncs that show's episodes from TMDB (`_episode_refresh.TMDBEpisodeRefresher`, cache bypassed, run in a SAVEPOINT so a failure only discards the refresh) and retries. This covers a new season or episode that TMDB has but the database does not yet. The refresh runs at most once per show per Parse run, the retry only happens if the refresh added episodes, and a dry run never refreshes (its preview does the same read-only lookup and reports a miss as "would leave unmatched unless the episode refresh finds it"). A TMDB failure is logged and treated as "nothing new".

**Stage 4c — LLM title match.** Only after that does the LLM pick from the show's episode list; a pick from another season than the declared one is discarded.

If there is still no episode, the file is set to `UNMATCHED` — `show_id` and the parsed season/episode are kept so **Resolve** is pre-filled — with an `error_message` saying what was not found (including the "season not detected" case, where neither the absolute-number nor the Season 1 fallback hit) and a `warn` event. It is not routed to the show root. Movies have no episode rows, so they are never refreshed and stay `MATCHED`.

**Side effects on a successful match:**
- The parsed name is added to `show.aliases` / `show.aliases_sources["user"]` (`services/alias_handling.add_alias`) — every subsequent file with that exact name skips the LLM entirely and resolves via the GIN index.
- `show.content_type` is backfilled from the LLM's parsed value **only if currently unset** — an existing value is never overwritten here.
- `show.local_path` is auto-populated via `_resolve_local_path` (content_type/media_type → base dir + `sys_name`) **only if** `show.content_type` is set, or `show.media_type == "movie"` (unambiguous either way). A show whose `media_type == "tv"` with no `content_type` set is intentionally left with `local_path=None` — TMDB's `"tv"` covers both real TV and anime, so guessing would risk routing to the wrong base directory. A warning is logged; someone has to `PATCH /shows/{id}` to set it manually.
- If the LLM returned `season=null` (anime absolute numbering) but the episode resolved successfully, `file.parsed_season` is backfilled from the resolved episode's actual `season_number` so `RouteOrchestrator` doesn't place the file at the show root by mistake.

`ParseOrchestrator.run()` takes both `on_progress` and `on_event` (issue #361) — every file gets a structured event on the Tasks page, not just a Docker log line: `info` on a match (dry-run or real), `warn` on the low-confidence gate or a no-show-found miss, `error` if parsing the file raised. This closes the gap that had already been fixed for path-import (issue #274) and for Route.

### 4. Route (`RouteOrchestrator`)

Moves every `MATCHED`/`ROUTING` file from staging to its final path. No show/episode *decisions* happen here — it's placement logic:

```mermaid
flowchart TD
    start["Files that are MATCHED or ROUTING, with a show"] --> path{"Show folder and both ends inside the media folders?"}
    path -- no --> err1["ERROR, not moved"]
    path -- yes --> ep{"Movie, or an episode row for this file?"}
    ep -- no --> hold["Held: UNMATCHED with a reason, not moved"]
    ep -- yes --> move["Move to Season NN / original filename"]
    move -- fails --> err2["ERROR, stays in staging"]
    move -- ok --> done[("ROUTED, episode tracked (movies: ROUTED only)")]
```

- Movies (`content_type` or `media_type == "movie"`) go directly to `show.local_path/filename`.
- Everything else with a known season goes to `show.local_path/Season NN/filename` — **NN is zero-padded by default, but `_season_dir_name` checks the show's directory for an existing unpadded `Season N` convention first** (single-digit seasons only; a show already using `Season 1`/`Season 2` keeps getting unpadded directories for new seasons rather than a mixed `Season 1` + `Season 03`).
- No season known → placed directly at the show root.
- Destination collisions get a numeric suffix (`file.1.mkv`, `file.2.mkv`, ...) rather than overwriting.
- The show folder and the destination must be inside a media library, and the source inside a library or the staging folder. A file that fails this check is not moved: it is marked `error` with the reason, and has to be matched again once the location is fixed.
- **The episode is settled before anything moves.** A non-movie file with no `episode_id` has it looked up from `parsed_season`+`parsed_episode` (or `absolute_episode_number` if the season is unknown). If there is none, the file is not moved: it becomes `UNMATCHED` with the reason in `error_message` and a `warn` event. A manual match does the same check straight away, using Parse's number lookup (season, episode groups, refresh, absolute number) with at most one refresh per show every five minutes. Sync's gap-fill phase retries held hand matches (the ones carrying a reason; a file you unlinked has none) and sends them back to `MATCHED`; picking the episode with **Fix episodes** or on the Data Quality page does too, as does a show rematch that finds it. The **Fix episodes** dialog also sets an already routed file back to `matched`, so the next Route moves it if its season folder changed. Switching a show's episode group drops its files' numbers and holds any not yet moved.

---

## Pipeline B — path-list import

Used for bulk-registering files that are **already in their final location** (e.g. an existing library being onboarded). Single task; one file content-type is declared explicitly at trigger time (`content_type: "anime" | "tv" | "movie"`, default `"anime"`) — nothing here is inferred from TMDB genre/language data the way the interactive "Add Show" flow does.

### 1. Line parsing (`path_parser.parse_line` / `parse_file`) — pure regex, no LLM at this layer

**Show directory resolution.** The caller (`_path_import` in `import_tasks.py`) maps `content_type` → `settings.local_{anime,tv,movie}_host_path` and passes that in as `root`.
- If the line falls under `root`: `show_dir` is the **first path segment below root**, full stop — regardless of how many extra directories (bonus-content folders, `Season 00`, anything) sit between it and the file. A season folder is looked for at *any* depth in between, not just the immediate parent.
- If `root` is omitted, or the line doesn't fall under it (mismatched configuration, path-style mismatch): falls back to the old heuristic — the file's immediate parent directory (or grandparent, if the parent is a season folder).

**Episode/season extraction (`_parse_episode`)** — ten patterns, in priority order, first match wins:

1. `SxxExx` / `SxxEyyy`
2. `NNxNN` (release-group style, e.g. `01x01`)
3. `Season N ... Episode N` long-form text
4. `Episode N` standalone
5. `Ep N` / `Ep. N`
6. `- N` at end-of-string or before a bracket
7. `N - Title` (episode number before a dash-separated title, title starts with a letter)
8. `N - Title` at start of stem (title may start with a digit)
9. Bare `Title NN` — a trailing 1-2 digit number separated from the title by nothing but whitespace, no dash or keyword (e.g. `Bamboo Blade 20.mkv`). Skipped entirely if the stem contains a non-episode asset marker (`NCED`, `NCOP`, `OP`, `ED`, `PV`, `CM`, `SP`, `OVA`, `OAD`) — those are left as `episode=None` so they fall through to the LLM, which knows to treat them as bonus content rather than a numbered episode.
10. Compact `SEEE`/`SSEEE` (e.g. `criminal.minds.201` → S02E01) — last resort, most ambiguous. A guess here also populates `ParsedPathEntry.absolute_candidate` with the **raw joined number** (e.g. `212` for `One Piece 212.mkv`, even though the guessed split is `S02E12`) — this is the disambiguation hook used later when the season/episode guess doesn't pan out (see below). Guesses whose encoded season disagrees with a season known from the directory are discarded outright.

### 2. Per-file show-name confirmation (`_import_show`)

Before resolving a show, `_import_show` no longer assumes every file grouped under a directory actually belongs to the show that directory name implies. For **every** entry it calls the shared `parse_filename(filename, self.llm)` (same function Pipeline A uses) purely to get an independent `show_name` signal, then checks it against the directory-resolved show via `_agrees_with_show` (same normalized-title-or-alias logic `_db_find_show` uses internally).

- **Only an LLM-confirmed disagreement (`parsed.llm_ok is True`) triggers a split.** If no LLM is configured, or a call fails and falls back to the heuristic parser, the extracted name is ignored for this check entirely — a generic filename with no real show title in it (e.g. `extras.mkv`) heuristically "extracts" its own cleaned name as `show_name`, which would disagree with every real show and wrongly split off a chunk of every import if it were trusted. This was found empirically during implementation, not designed in up front.
- A disagreeing file is pulled out of the group and resolved independently — full DB/TMDB resolution against its *own* extracted name (`_resolve_show`, the same show-resolution logic described below, shared between the primary directory-derived group and any split-off secondary one) — instead of being silently matched against the directory's show.
- `_import_show` therefore returns `list[ShowImportResult]` rather than one — usually a single entry (the whole directory is one show), but more if the directory turned out to contain files from more than one show. `run()` flattens the list when aggregating into `PathImportResult`; `shows_processed` still counts directories, not resolved shows.
- A split-off secondary show does **not** get `local_path` auto-set from `entries[0].show_root` — that value reflects the *directory's* root (the primary show's location), not the secondary show's actual location, so writing it would point the wrong show at the primary show's folder. The show is still fully created/matched; only the auto-path step is skipped, with a warn event pointing at manual configuration via `PATCH /shows/{id}` — same pattern as the SFTP pipeline's own "content_type unknown" skip.

### 3. Show resolution (`_resolve_show` → `_db_find_show` / `_tmdb_create_show`)

- DB lookup: `_db_find_show` calls the same shared `services/show_lookup.find_show_by_name(session, name)` Pipeline A uses, but with `fuzzy=False` (the default) — GIN-indexed alias containment, then **exact** case-insensitive title match, deliberately *not* a substring match, so `"Daredevil"` never accidentally resolves to `"Daredevil: Born Again"`.
- Not found → TMDB search (`media_type="tv"` only). A normalized-exact title match wins outright; otherwise the LLM disambiguates among the top candidates (`services/episode_match_llm.llm_pick_candidate`, given up to 10 candidate titles + years — scanned across *all* returned candidates, not just the top 5), falling back to TMDB's top-relevance result if the LLM is unavailable or doesn't pick one confidently.
- A newly created show gets `content_type` set to exactly whatever was passed to the import task — never inferred.
- `show.local_path` is set to `entry.show_root` (the literal directory the files were already found under) the first time it's unset, for the primary directory-derived group only (see above for why a split-off secondary group skips this) — no base-path + `sys_name` construction needed, since these files are already in place.
- Episodes are synced via `TMDBOrchestrator`, and aliases via `alias_orchestrator.generate_aliases` (TMDB alternative titles from JP/US/GB/KR country codes or transliteration-flagged entries, plus optional LLM-generated aliases, plus any preserved user-added aliases — merged into the same flat GIN-indexed array Pipeline A reads).
- `TMDBOrchestrator.ensure_episode_group_map` also runs here (best-effort, exceptions swallowed) whenever a resolved show already has episodes but has never had its `episode_group_map` built — see [episode_group_map](#episodeabsolute_episode_number-is-now-populated-via-tmdb-episode_groups) below. This runs even in `dry_run`, since it only backfills derived TMDB cache data and doesn't touch anything user-visible.

### 4. Episode resolution (`_find_episode`)

Delegates the actual DB lookups to the same shared `services/episode_lookup.resolve_episode(session, show_id, season, episode)` Pipeline A uses, but wraps it with extra fallbacks Pipeline A doesn't need (the directory structure already gives this pipeline a season/episode guess to refine, where Pipeline A only has a bare filename):

Scan Local Files uses this same matcher.

```mermaid
flowchart TD
    start["A file path"] --> read["Season = season folder, else filename. Episode = regex (2)"]
    read --> num{"Episode number found?"}
    num -- no --> llm{"LLM reads a number from the filename?"}
    num -- yes --> s{"Season + N, then episode-group remap: a row?"}
    llm -- yes --> s
    llm -- "no: match by title" --> l{"LLM picks from the episode list, season allowed?"}
    s -- miss --> a{"Filename says no season or 1: N as absolute a row? (4)"}
    a -- miss --> l
    l -- miss --> no["unmatched"]
    s -- hit --> ok["Episode proposed"]
    a -- hit --> ok
    l -- hit --> ok
```

1. If regex found no episode at all, `services/episode_match_llm.llm_parse_episode` (lightweight prompt — season/episode only, no show name needed since the directory already told us that) attempts to fill it in from the bare filename.
2. `season` known → `resolve_episode` exact `(season_number, episode_number)` lookup.
3. **On a miss with `season > 1`**: tries `services/episode_group_mapping.resolve_declared_season(show.episode_group_map, season, episode)` first — a declared season/episode that doesn't exist in TMDB's real structure (e.g. a fansub's `Season 02` cour-folder for a show TMDB tracks as one absolute season) gets remapped to the real `(season, episode)` and re-looked-up via `resolve_episode`. If that doesn't resolve either, and the filename itself does not state season 2 or later (`season_folders.may_read_as_absolute`), falls back to an absolute-number lookup (`resolve_episode(..., season=None, episode=absolute_guess)`, using `entry.absolute_candidate` when the entry came from the ambiguous compact-code guess, or the bare episode number otherwise) *before* finally trying the LLM. This is what correctly resolves `One Piece 212.mkv` (guessed `S02E12`, but `212` is the real absolute episode) and `Bleach - 260 Conclusion!...avi` (same shape) without ever hitting the LLM.
4. `season == 1` or unknown → same absolute-number lookup (no remap attempt — the remap step is specifically for a *mismatched* declared season), then the full-episode-list LLM match (`services/episode_match_llm.llm_match_episode` — sends the show's entire episode list + filename, asks the LLM to pick one).

#### Declared seasons

A season folder is one named `Season 2`, `Season2`, `S2`, `S02` or `Specials` (season 0); `services/season_folders.season_of_folder` reads it for both import and scan, and a specials folder wins over any other season folder on the path. Filing a matched file reuses an existing folder for its season, whatever its spelling. Under Season 1, a compact number such as `212` is read as an absolute episode number. The season it names, or else the one in the filename, is *declared*. A hit from the absolute-number lookup or the LLM episode list is kept only if it is in the declared season (`season_accepts`). Two exceptions: a declared Season 1 accepts any season, because continuously numbered shows are often kept entirely under `Season 1`; and a season guessed from a compact code (`212`) outside any season folder declares nothing. The `episode_group_map` remap is a deliberate TMDB mapping and is not restricted. So `Season 2/Show - 30.mkv`, for a show TMDB lists as one season with no episode group, stays unmatched. A specials file on a show that does not sync specials is reported with a hint to enable them.

The old positional `ROW_NUMBER()`-over-episodes fallback this doc used to describe here is gone — it was a blind guess that this whole redesign (issue #330/#332) replaced with the TMDB-`episode_groups`-derived remap and absolute-number column, both of which are based on real TMDB data rather than positional order.

**Side effects on a match:** `mark_episode_tracked` sets `file_tracked=True`, `tracked_filename`, `tracked_source="import"`. A synthetic `DownloadedFile` row is created (`remote_path="synthetic-import://<raw_path>"`, `status=ROUTED`) purely so the file shows up correctly on the Files page — it never enters the match/route pipeline; reassigning it later goes through the dedicated `assign-import` endpoint, which also keeps this row's `episode_id` in sync.

Every LLM call site in this pipeline (`services/episode_match_llm.llm_parse_episode`, `llm_match_episode`, `llm_pick_candidate`) emits a structured event via `on_event` on both success and failure — attempted, resolved values, or the specific failure reason — visible on the Tasks page's event log. The final "No match" event reflects whatever the LLM actually resolved, not the pre-LLM regex output.

---

## Show-scoped scan (Scan Local Files) — episode matching without a full pipeline

`POST /shows/{show_id}/scan-local-files` (`services/path_parser.scan_show_directory`) is a third way to discover files, for a single already-known show. It doesn't resolve *which* show a file belongs to — the show is a request parameter, not something extracted from the file — so it only needs the *episode*-matching half of Pipeline B, not show resolution.

```mermaid
flowchart TD
    start["Each file under the show folder that has no episode"] --> ep{"Matcher found an episode?"}
    ep -- no --> un["unmatched: pick the episode yourself"]
    ep -- yes --> tr{"Taken? Tracked by a live file, or claimed earlier in the scan (3)"}
    tr -- yes --> cf["conflict"]
    tr -- no --> ma["matched: waits for Link or Confirm All"]
    cf -- "you replace" --> ma
    ma -- "you confirm" --> mv["Move into the season folder, reuse the file's record"]
    mv -- fails --> err["Nothing linked, see the API log"]
    mv -- "known file" --> real[("ROUTED, tracked 'match'")]
    mv -- "new file" --> new[("synthetic row, tracked 'import'")]
```

- **Directory walk.** Walks `show.local_path` recursively (`os.walk`, following symlinked season folders that stay inside the media libraries), reusing `services/file_filters.py`'s extension allowlist and sample/screens/thumbs.db exclusion — the same rules the SFTP scan pipeline applies, which path import shares. Season is detected from any [season folder](#declared-seasons) above the file, and episode number from the filename, both reusing the same `_parse_episode`/`_detect_season_from_segments` helpers `parse_line` uses for bulk import, so the two features can't drift apart on parsing behavior.
- **Episode matching.** Each candidate file is resolved via `services/episode_file_matching.match_entry_to_episode` — extracted out of Pipeline B's `_find_episode` so both features share one implementation (regex heuristics → `episode_group_map` remap → absolute-number lookup → LLM fallback) instead of two copies. A file is skipped only if its `DownloadedFile` record links an episode, is ignored, or is still being processed; `services/file_path_lookup.PathIndex` compares decoded paths exactly, and matches this show's synthetic-import records on parent folder plus filename because those may hold host-side paths.
- **Result, not a write.** The scan persists no match. It does save two things: `missing` statuses, updated first (below), and any episodes added by the refresh. When a file's season and episode are not stored, the show's episodes are refreshed from TMDB (at most once every five minutes, shared with manual match) before the number is read as absolute or the LLM is asked, in the same order as Parse. Each file comes back with a proposed episode and a `status`: `matched` (untracked, ready to confirm), `unmatched` (nothing resolved), or `conflict` (the proposed episode is already tracked by a different file, or is linked by another record, or was already claimed by an earlier row in the same scan — e.g. a duplicate). Confirming a `matched` row calls `POST /shows/{show_id}/episodes/{episode_id}/link-file`, the same endpoint the manual **Match File** action uses (`orchestrators/episode_link_orchestrator.py`). It moves the file into its season folder, then reuses the file's unlinked record if there is one. Otherwise it creates a display-only, already-`ROUTED` synthetic `DownloadedFile` via `services/synthetic_file.py` (the same helper bulk path-import's `_create_synthetic_import_file` uses) and marks the episode tracked with `tracked_source="import"`, keeping it in the same `assign-import` reassignment pool as bulk-imported episodes. An episode held only by `missing` files is offered as `matched` with `replaces_missing`, and `link-file` accepts it without `replace`. Before proposing, the scan reconciles `missing` status (`services/file_reconciliation.py`): it does nothing when the show folder is not there, checks synthetic-import rows only when their path is inside that folder, and restores a library file to `routed`. Manual match and relink flag a second copy of an episode (`duplicate_of_file_id`) as Parse does, and `matched_by` is `llm` only when the LLM read the filename or picked the episode.

---

## Filenames and directory names with non-UTF-8 bytes

`scan_show_directory` reads live filesystem paths with `os.walk`, unlike the rest of the app, which mostly deals in already-clean, DB-stored strings. A filename — or a show's own directory name — that isn't valid UTF-8 (typically a legacy Latin-1/cp1252 name from an older Windows/NAS-authored library) decodes via Python's `surrogateescape` handler into a lone surrogate codepoint, which crashes the instant anything tries to JSON-encode or DB-write it. See [Architecture — Filesystem paths with non-UTF-8 bytes](architecture.md#filesystem-paths-with-non-utf-8-bytes) for the full design; summarized here as it affects this pipeline specifically:

- **`services/path_transport.encode_path_bytes`/`decode_path_bytes`** percent-encode only the genuinely non-UTF-8 byte(s) (plus literal `%`) so a `ScannedFileMatch.path` survives the JSON round trip from scan response to `link-file` confirm request byte-exactly. `link_episode_file` decodes back to the original bytes right before the `Path.is_file()` check; everything else (DB storage, dedup comparison) keeps using the encoded form, so it stays deterministic.
- **Display uses a separate, lossier path.** `decode_path_bytes_for_display` tries `cp1252` before falling back to `U+FFFD`, so the Episode list, Orphans, and Files pages show the recovered accented character (`Fiancée`) rather than the percent-encoded form (`Fianc%E9`) or a placeholder glyph. `Episode.tracked_filename` (echoed back verbatim by `assign-import` for an exact-match lookup) stays byte-exact; `EpisodeList.tracked_filename_display` / `OrphanRead.tracked_filename_display` are the display-only computed fields.
- **A show's own directory can hit this too.** `_resolve_show_root` falls back to scanning the parent directory for an entry whose raw bytes decode as cp1252 to the expected name, when a literal `Path(show.local_path).is_dir()` check fails — otherwise the scan silently returns zero files with no indication why.

---

## Content type — three different mechanisms, by entry point

There is no single "decide content type" function; each entry point does it differently:

| Entry point | Mechanism |
|---|---|
| Interactive "Add Show" (`POST /shows`, search modal / watchlist) | `_infer_content_type` (`shows.py`): `media_type == "movie"` → `movie`; Animation genre (TMDB genre id 16) **and** (`original_language == "ja"` or `"JP"` in `origin_country`) → `anime`; else → `tv`. |
| Path-list import | Whatever `content_type` was passed to the import task at trigger time. Never inferred. |
| SFTP match pipeline | Whatever the LLM's `content_type` field said for that filename, backfilled onto the show **only if `show.content_type` was previously unset**. |

## `local_path` — two different construction paths

- **Interactive Add / SFTP match pipeline**: `base_dir(content_type or media_type) / sys_name`, computed by `_auto_local_path` (`shows.py`) or the near-identical `ParseOrchestrator._resolve_local_path` — same mapping, duplicated in two places, both producing a *container-side* `PurePosixPath`.
- **Path import**: the literal `show_root` directory the files were already found under — no base-path construction, since path-import's whole premise is "these files are already correctly placed." Skipped entirely for a split-off secondary show (see per-file show-name confirmation above) — `show_root` reflects the directory it was split *out of*, not this show's actual location, so it's left unset for manual configuration instead.

---

## The two matchers, and what else changes links

| | Parse | Scan Local Files and path import |
|---|---|---|
| Who reads the filename | LLM first; regex fills gaps or replaces it | Regex first; LLM only when no number is found |
| Season, highest priority first | Filename, season name, season folder | Season folder, filename |
| Season folders recognised | `Season 2`, `S02`, `Specials` | Same |
| TMDB refresh on a miss | Yes, once per show per run | Scan: once per show every five minutes. Import: no |

### Manual actions

| You do this | Effect on the link |
|---|---|
| Scan Local Files → Link, or type a path | Refused if the episode is tracked (unless replacing, or its files are all missing), the path is outside the show folder, or the file belongs to another show or is being processed. |
| Match file → existing file, or Fix Eps | Links, tracks `match`, takes the episode's numbers, marks the file set by hand. A held file goes to Route. In the Fix Eps dialog, any file goes back to `matched`, so the next Route moves a routed file if its season folder changed. Refused (409) if the episode is tracked by another file. |
| Fix Eps → none, or Clear assignment | The file becomes `unmatched` and set by hand, its numbers dropped, so Parse leaves it alone. Scan still offers it, but not in Confirm All. Clear assignment deletes synthetic rows. |
| Resolve / Fix Show (choose a show) | Looks up the numbers already on the file as Parse does: season, episode groups, a TMDB refresh, then the absolute number. No title or LLM match. A hit links and tracks it; a miss holds it with the reason. |
| Retry auto-match | Back to `downloaded` with no show or episode; Parse reads it again. |
| Data Quality → resolve orphan | Links the episode you pick and queues a held file for Route. |
| Assign imported name | Moves the tracked filename to another episode. No file moves. |

### Other events

| Event | What happens to links |
|---|---|
| Sync, gap-fill step | Refreshes shows with waiting files, then retries `matched` files and hand-matched held files. A file you unlinked is not retried. |
| Sync Episodes / metadata refresh | Updates rows by TMDB id, so links follow the row. |
| Switch a show's episode group | Files lose their numbers and links; any not yet moved is held for you. |
| Rematch a show to another TMDB id | Rows are rebuilt and files reattached by (season, episode), otherwise orphaned. |

---

## Data model reference

**`Show`** — fields relevant to matching/routing: `content_type` (see above), `media_type` (TMDB's own `tv`/`movie`, never user-editable), `sys_name` (filesystem-safe directory name, derived from title), `local_path`, `aliases` (flat, GIN-indexed `list[str]`, lower-cased), `aliases_sources` (`{"tmdb": [...], "llm": [...], "user": [...]}` — the provenance map the UI reads/writes; `aliases` is always the deduplicated union), `season_aliases` (`{lower-cased name: season_number}` — user-entered season names such as arc titles; separate from `aliases`, see Stage 3b)., `sync_specials` (bool; opts the show into TMDB season 0 sync, as does a season name mapped to 0 — see Stage 3b)

**`Episode`** — `season_number`, `episode_number`, `absolute_episode_number` (see [below](#episodeabsolute_episode_number-is-now-populated-via-tmdb-episode_groups)), `file_tracked` / `file_tracked_at` / `tracked_filename` / `tracked_source` (set by `mark_episode_tracked`, `tracked_source` is `"match"` or `"import"` depending on which pipeline tracked it).

**`Show.episode_group_map`** — a small JSON dict, `to_storage_map()`'s output from `services/episode_group_mapping.py`: a declared-season → real-`(season, episode)` remap built from TMDB's `episode_groups` (type-6 "Production" or type-2 "Absolute"). Three-state semantics, not just set/unset: `None` means "never checked" (triggers a lazy backfill via `TMDBOrchestrator.ensure_episode_group_map`), `{}` means "checked, this show has no qualifying groups" (a real, cached negative — never re-fetched), and a populated dict means remap data is available. Reset to `None` on any TMDB-identity-changing rematch so a stale map from the old identity can't be misapplied to the new episode set.

**`DownloadedFile`** — `status` (state machine documented on the model itself: `discovered → downloading → downloaded → matched/unmatched → routing → routed`, plus `error` from any stage and the terminal `seeded` state from the one-time baseline operation), `matched_by` (`llm` / `heuristic` / `manual`), `parsed_show_name` / `parsed_season` / `parsed_episode` / `parsed_confidence` / `parsed_content_type` (Pipeline A only — path-import's synthetic rows don't populate these).

---

## Known gaps and divergences

These are real, current behaviors worth knowing about when debugging a specific file — not proposals.

#### Still open

1. **A new episode can be unmatched in path import although Sync would find it.** Import uses the episodes already stored for a show; it does not refresh TMDB on a miss.

#### Deliberate

2. **Sync and Scan can pick different seasons for one file.** Parse trusts the filename, then a season name, then the season folder, since a downloaded file may have no folder that says anything. Scan works inside one show's folder and trusts the season folder first, so `Season 2/Show S01E05` reads as S01E05 by Sync and S02E05 by Scan.
3. **An episode can still show tracked although its file is gone.** Tracking is never cleared automatically. The file is marked `missing` and no longer blocks a replacement. Scan checks only when the show folder is reachable, and checks imported records only inside that folder.
4. **A file in Season 1 can link to an episode of a later season.** For continuously numbered shows, a declared Season 1 accepts an absolute number or an LLM pick from any season.
5. **Movie files can be marked missing while a share is down**, if the unmounted mount point remains as an empty folder. Only the status changes; nothing is moved or untracked.

#### `Episode.absolute_episode_number` is now populated via TMDB `episode_groups` (issue #330/#332, fixed)

This section used to describe `absolute_episode_number` as effectively always `None` — TMDB's raw `/tv/{id}/season/{n}` response never actually returns an `absolute_number` field, and nothing processed the separately-fetched `episode_groups` summary into per-episode numbers, so the column was a permanent no-op and every absolute-number lookup silently fell through to a blind `ROW_NUMBER()` positional guess.

That's been replaced. `services/episode_group_mapping.py` reads a show's TMDB `episode_groups` summary, looks for a type-6 ("Production") or type-2 ("Absolute") group, and derives both a declared-season remap (`Show.episode_group_map`, see [Data model reference](#data-model-reference)) and per-episode `absolute_episode_number` backfill from whichever group it finds. `TMDBOrchestrator.sync_episode_group_map` does the actual DB writes; `ensure_episode_group_map` is the lazy trigger for shows that already have episodes but haven't had a map built yet (called from show creation, rematch, and path-import's `_resolve_show`). The `ROW_NUMBER()` fallback described in an earlier version of this doc is gone — deleted, not just superseded — both pipelines' absolute-number lookups now go through `services/episode_lookup.resolve_episode`, which only ever checks the real `absolute_episode_number` column, with a `season=1` fallback if that misses too. A show whose TMDB entry has no type-2/type-6 groups at all (common — most shows don't need this) simply never gets `absolute_episode_number` populated; `episode_group_map` caches that as `{}` rather than `None` so it isn't re-checked on every subsequent sync.

#### Four separate LLM prompts are involved in matching, at different levels of detail

`src/jidou/services/prompts/parse_filename.txt` (used by `filename_parser.parse_filename`, shared by both pipelines) is a full, detailed spec — 9 rule sections, worked examples, extracts show name + season + episode + content type + CRC32 + confidence + reasoning in one call. Path-import calls it once per file purely for the `show_name` field (see per-file show-name confirmation above) — the `season`/`episode`/`content_type`/`crc32` it also returns are discarded there, since `path_parser.py`'s own regex plus path-import's other prompts already own that job. Path-import's own three narrower prompts (`_LLM_EPISODE_PARSE_SYSTEM`, `_LLM_SYSTEM`, `_LLM_SHOW_MATCH_SYSTEM`, all in `services/episode_match_llm.py`) remain intentionally much narrower — season/episode only, or episode-list matching, or TMDB candidate picking. Tuning the shared `parse_filename.txt` prompt now affects both pipelines' show-name extraction; tuning any of path-import's other three affects only that one narrow step.

#### Remakes/reboots sharing a directory name collide (issue #271, open)

Both pipelines resolve a show by exact title/alias match with no year or TMDB-ID disambiguation. A classic show and its recent remake using the same on-disk directory name (`Rurouni Kenshin`, `Ranma 1/2`, etc.) will resolve to whichever one was created first — the second is never even attempted against TMDB independently. Manually adding a `(YYYY)` suffix to work around this breaks TMDB search entirely instead (that literal string doesn't match TMDB's title field), which is actively worse. No fix implemented yet; deferred by explicit choice. Note this is a *different* problem from the truncated-title case below — a `(YYYY)` suffix is user-added text that doesn't match TMDB at all, whereas per-file show-name confirmation (fixed, see Pipeline B above) only helps when a file's own name independently identifies the correct show; it doesn't disambiguate two shows that legitimately share one directory name with no distinguishing per-file signal either.

#### Truncated directory names can still land on the wrong TMDB show on first resolution

Per-file show-name confirmation (issue #282, fixed) closes the "wrong resolution persists forever" half of this problem — a file whose own name disagrees with a bad directory-based resolution now gets caught and re-resolved independently. But the *first* resolution attempt for a heavily truncated directory name (long titles shortened on disk for Windows path-length reasons) still isn't a confident one: `_normalize_title`'s exact-match check only strips punctuation/whitespace, no truncation tolerance, so it falls to LLM disambiguation (prompt written for "omitted article/subtitle," not "extreme truncation" — plausibly still works, not guaranteed) or, with no LLM, TMDB's raw #1 relevance result with no confirmation at all. If every file in that directory happens to agree with each other (the common case — one show, one truncated name), per-file confirmation has nothing to disagree with and won't catch a wrong pick.
