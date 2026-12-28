# Setup

Full installation guide covering Docker, bare-metal, environment variables, SFTP, TMDB, and API authentication.

---

## Docker (recommended)

### Prerequisites

- Docker Desktop ≥ 4.x (Windows/macOS) or Docker Engine + Compose plugin (Linux)
- A TMDB API key — register at https://www.themoviedb.org/settings/api (free)

### Steps

```bash
git clone https://github.com/jamesbconner/Jidou.git
cd Jidou

cp .env.example .env
# Edit .env — at minimum set TMDB_API_KEY

docker compose --profile default up --build -d
docker compose exec jidou-api alembic upgrade head
```

The `default` profile starts all five services: `postgres`, `redis`, `jidou-api`, `jidou-worker`, `jidou-frontend`.

![docker compose up output](screenshots/docker-compose-up-output.png)

### Profiles

| Profile | Services started |
|---------|-----------------|
| `default` | All five (recommended) |
| `frontend` | `jidou-frontend` only (add to an existing stack) |

---

## Bare-metal (Python + Node)

Use this for development or when you prefer not to run the application in containers.

### Python environment

```bash
# Install uv if you don't have it
curl -LsSf https://astral.sh/uv/install.sh | sh

# Install all dependencies (including dev extras)
uv sync --extra dev

# Start only the infrastructure containers
docker compose up postgres redis -d

# Run database migrations
uv run alembic upgrade head

# Start the API with hot reload
uv run uvicorn jidou.main:app --host 0.0.0.0 --port 8192 --reload

# Start the Celery worker (separate terminal)
uv run celery -A jidou.workers.celery_app worker --loglevel=info
```

### Frontend

Frontend work needs **Node 24**. `.nvmrc` at the repo root pins the exact version, so run `nvm use` first. `npm ci` fails on older Node versions (the npm that ships with Node 22 rejects the lockfile as out of sync); switch Node rather than running `npm install`, which would rewrite `package-lock.json`.

```bash
nvm use              # reads .nvmrc (Node 24)
cd frontend
npm ci
npm run dev          # dev server at http://localhost:5173
```

The Vite dev server proxies `/api`, `/ws`, `/docs`, and `/openapi.json` to `http://localhost:8192`.

---

## Environment variables

All configuration lives in `.env`. Copy `.env.example` and fill in the values.

### Required

| Variable | Description |
|----------|-------------|
| `TMDB_API_KEY` | TMDB v3 API key |
| `DATABASE_URL` | Async PostgreSQL URL (`postgresql+asyncpg://user:pass@host/db`) |

### Ports

| Variable | Default | Description |
|----------|---------|-------------|
| `FRONTEND_PORT` | `3100` | Host port for the React UI (nginx) |
| `API_PORT` | `8192` | Host port for the FastAPI backend |
| `POSTGRES_PORT` | `5432` | Host port for PostgreSQL |
| `REDIS_PORT` | `6379` | Host port for Redis |

### Media paths

Each path has two variables: a **host path** (used in the Docker volume mount) and a **container path** (used by the Python application). On Linux/macOS they can be the same value; on Windows they must differ because the container always uses Linux paths.

| Variable | Description |
|----------|-------------|
| `LOCAL_STAGING_HOST_PATH` | Where downloaded files land (host side) |
| `LOCAL_STAGING_PATH` | Same path inside the container |
| `LOCAL_TV_PATH` | Destination for `tv` content |
| `LOCAL_ANIME_PATH` | Destination for `anime` content |
| `LOCAL_MOVIE_PATH` | Destination for `movie` content |

**All media must live inside these folders.** Jidou only reads, lists or moves media inside the three library paths, plus the staging path for downloads. Every show's folder must be under one of the libraries, and a symlink that leads outside them is not followed. To use another drive, mount it inside a library folder.

**Windows example:**
```env
LOCAL_STAGING_HOST_PATH=D:\media\staging
LOCAL_STAGING_PATH=/data/staging
LOCAL_TV_PATH=/data/media/tv
```

### API authentication

By default authentication is disabled (safe for isolated local deployments).

To enable it, generate a key and add it to `.env`:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

```env
JIDOU_API_KEY=your_generated_key_here
```

All `/api` requests must then include:
```
X-API-Key: your_generated_key_here
```

When using Docker Compose, the nginx frontend injects this header automatically — you do not need to configure the browser.

### SFTP

| Variable | Default | Description |
|----------|---------|-------------|
| `SFTP_HOST` | — | Remote server hostname |
| `SFTP_PORT` | `22` | SSH port |
| `SFTP_USERNAME` | — | SSH username |
| `SFTP_PASSWORD` | — | Password (or use key-based auth) |
| `SFTP_KEY_FILE` | — | Host path to SSH private key (Docker mounts it read-only) |
| `SFTP_KEY_PATH` | — | Container path where the key is mounted |
| `SFTP_REMOTE_PATHS` | `/` | Comma-separated remote directories to scan |
| `SFTP_NOSCAN_PATHS` | (empty) | Comma-separated remote paths (or subdirectories of a scanned path) whose files are discovered/downloaded but never parsed, matched, or routed — see [Excluding non-media files](features.md#excluding-non-media-files-from-matching) |
| `SFTP_MAX_WORKERS` | `8` | Parallel download threads |

### LLM (optional)

| Variable | Default | Description |
|----------|---------|-------------|
| `LLM_PROVIDER` | `none` | `openai`, `anthropic`, `ollama`, `lm-studio`, or `none` |
| `LLM_API_KEY` | — | API key for cloud providers |
| `LLM_BASE_URL` | — | Base URL for local providers |
| `LLM_MODEL` | — | Model identifier |

**Examples:**
```env
# OpenAI
LLM_PROVIDER=openai
LLM_API_KEY=sk-...
LLM_MODEL=gpt-4o-mini

# Local Ollama (Docker)
LLM_PROVIDER=ollama
LLM_BASE_URL=http://host.docker.internal:11434
LLM_MODEL=llama3

# Disabled — heuristic matching only
LLM_PROVIDER=none
```

### TMDB

| Variable | Default | Description |
|----------|---------|-------------|
| `TMDB_RATE_LIMIT_PER_SECOND` | `0.5` | Max TMDB calls per second (do not exceed 1.0) |
| `TMDB_CACHE_TTL` | `604800` | TMDB metadata response cache TTL in seconds (7 days — show/episode data changes rarely) |
| `TMDB_CACHE_MAXSIZE` | `25000` | Max entries in the Redis-backed TMDB response cache |

### Images

Poster/backdrop images are proxied and cached to disk rather than the frontend hotlinking `image.tmdb.org` — see [Image caching](features.md#image-caching).

| Variable | Default | Description |
|----------|---------|-------------|
| `IMAGE_RATE_LIMIT_PER_SECOND` | `5.0` | Max image fetches per second — separate from `TMDB_RATE_LIMIT_PER_SECOND`, since `image.tmdb.org` is a different host from the metadata API |
| `IMAGE_CACHE_BACKEND` | `disk` | Cache storage backend |
| `IMAGE_CACHE_HOST_PATH` | `/data/image-cache` | Where cached image bytes land (host side) |
| `IMAGE_CACHE_PATH` | `/data/image-cache` | Same path inside the container |
| `IMAGE_CACHE_EXPIRATION_ENABLED` | `true` | Whether the daily purge task runs at all; `false` keeps cached images indefinitely |
| `IMAGE_CACHE_RETENTION_DAYS` | `180` | How long a cached image is kept before the purge task deletes it (ignored if expiration is disabled) |

### Scheduled tasks

Beat-triggered jobs need the `jidou-beat` service; restart it to apply changes to the sync and RSS import schedules. The show metadata refresh is **on by default**, unlike the sync and RSS import schedules. It re-fetches TMDB metadata for a capped batch of the stalest or most suspect shows (never user-managed fields), which keeps the RSS subscription recommendations accurate.

The refresh's **enabled flag, hours and per-run limit are editable on the Settings page** (Services tab, under Schedules) and apply to the next hourly check with no restart. The three variables below are only the starting values, used until something is saved there; the interval and lookback variables are environment-only. Beat checks every hour whether the refresh is due, so a change takes effect at the next top of the hour.

| Variable | Default | Description |
|----------|---------|-------------|
| `SHOW_METADATA_REFRESH_SCHEDULE_ENABLED` | `true` | Turn the scheduled refresh on or off (starting value; editable in Settings) |
| `SHOW_METADATA_REFRESH_SCHEDULE_HOURS` | `4` | Comma-separated UTC hours to fire, 0–23 (e.g. `4,16`) (starting value; editable in Settings) |
| `SHOW_METADATA_REFRESH_LIMIT_PER_RUN` | `10` | Max shows refreshed per run, 1–500 (per run, not per day). A TV show costs 3 TMDB calls (starting value; editable in Settings) |
| `SHOW_METADATA_REFRESH_STALE_DAYS` | `30` | Re-check interval for shows with an unknown status |
| `SHOW_METADATA_REFRESH_AIRING_DAYS` | `7` | Re-check interval for shows still airing |
| `SHOW_METADATA_REFRESH_ENDED_DAYS` | `90` | Re-check interval for ended, cancelled and released shows |
| `SHOW_METADATA_REFRESH_LOOKBACK_YEARS` | `5` | Skip shows whose last air date is older than this |

### RSS feed browsing

The RSS page's **Browse** action fetches feed URLs from the backend — see [RSS feed integration](features.md#rss-feed-integration).

| Variable | Default | Description |
|----------|---------|-------------|
| `FEED_RATE_LIMIT_PER_SECOND` | `0.5` | Max outbound RSS feed fetches per second (range 0.1–2.0), shared across all feed hosts — separate from `TMDB_RATE_LIMIT_PER_SECOND` and `IMAGE_RATE_LIMIT_PER_SECOND` |

### Celery worker

| Variable | Default | Description |
|----------|---------|-------------|
| `CELERY_CONCURRENCY` | `4` | Worker process count |
| `CELERY_PREFETCH_MULTIPLIER` | `1` | Tasks prefetched per worker (keep at 1 for long tasks) |

---

## Database migrations

```bash
# Apply all pending migrations
uv run alembic upgrade head
# or inside Docker:
docker compose exec jidou-api alembic upgrade head

# Show current revision
uv run alembic current

# Roll back one migration
uv run alembic downgrade -1

# Create a new migration (after model changes)
uv run alembic revision --autogenerate -m "add index on files.status"
```

### Migration history

All migrations up to and including the original `0002`–`0004` set were squashed into a single `0001_initial` baseline once the schema stabilized — there is no upgrade path from a pre-squash database; wipe and re-migrate (see [Wiping and reinitializing the database](troubleshooting.md#wiping-and-reinitializing-the-database)) or restore from an export.

| Revision | Description |
|----------|-------------|
| `0001_initial` | Full baseline schema: `shows`, `episodes` (incl. `file_tracked`/`file_tracked_at`/`tracked_filename`/`tracked_source`), `downloaded_files`, `background_tasks`, `watchlist`, `orphaned_tracking_records`, `rss_feeds`, `rss_subscriptions`, `rss_config_snapshots`, `app_settings` |
| `f437cd782b1b` | Add index on `episodes.air_date` (calendar page query) |
| `287c0908e5d1` | Add `scanned_directories` table (shallow-scan redesign, issue #355) |
| `a563ec7cddae` | Add `ignored` to the `filestatus` enum plus `downloaded_files.ignored_reason` (noscan paths / manual ignore) |
| `6d2f4a9c7e13` | Add `shows.list_poster_path` / `shows.detail_poster_path` (manual poster overrides) |
| `e00342464620` | Add `rss_feeds.regex_include_hint` / `regex_exclude_hint` |
| `c3d4e5f6a7b8` | Replace `rss_feeds.regex_include_hint` with `regex_include_samples` (JSONB, up to 3 sample+hint pairs) |
| `b1a2c3d4e5f6` | Add `episodes.watched` / `watched_at` (watched tracking, independent of `file_tracked`) |
| `c2d3e4f5a6b7` | Add `downloaded_files.crc32` |
| `d3e4f5a6b7c8` | Split `downloaded_files.crc32` into extracted/declared/computed columns |
| `e4f5a6b7c8d9` | Add `shows.track_missing_episodes` (per-show opt-out for the calendar's `missing` status and Sync Missing) |
| `f5a6b7c8d9e0` | Add `shows.active_episode_group_id` (manual TMDB episode-group selection) |
| `a1b2c3d4e5f6` | Add `missing` to the `filestatus` enum (Scan Local Files path reconciliation) |
| `b8c9d0e1f2a3` | Add `shows.sync_specials` (per-show opt-in to sync TMDB season 0 Specials) |

---

## Verifying the installation

```bash
# Deep health check — returns per-service status
curl http://localhost:8192/api/admin/health

# Or via make.py (API must be running)
uv run python make.py health
```

A healthy response looks like:
```json
{
  "healthy": true,
  "services": {
    "database": { "ok": true, "latency_ms": 2.1, "alembic_version": "0001_initial" },
    "redis": { "ok": true, "latency_ms": 0.8 },
    "celery": { "ok": true, "latency_ms": 45.2, "workers": ["celery@worker-1"] },
    "tmdb": { "ok": true, "configured": true },
    "sftp": { "ok": true, "configured": true },
    "llm": { "ok": true, "configured": false, "error": "not configured" }
  }
}
```
`redis`, `tmdb`, `sftp`, and an unconfigured `llm` report `ok: true` when simply not configured (an optional service can't drag overall `healthy` to `false`) — check each service's own `configured`/`error` field, not just `ok`, to tell "working" apart from "not set up." `celery` actually pings workers via the Celery control API, not just checking that the Redis broker is reachable. `tmdb`/`sftp`/`llm` are configuration-presence checks only, to avoid burning rate limit or making a live call on every health check — use `POST /api/config/test/{tmdb,sftp,llm}` for an actual connectivity probe.

![Admin health check response](screenshots/admin-health-response.png)
![Settings page](screenshots/settings-page.png)

See [Troubleshooting](troubleshooting.md) if any service reports an error.
