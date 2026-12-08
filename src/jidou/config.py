"""Application configuration via pydantic-settings."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", case_sensitive=False, extra="ignore"
    )

    # Application
    app_name: str = "Jidou"
    debug: bool = False

    # API key auth — when set, all /api routes require X-API-Key: <value>.
    # Leave unset (or empty) to disable auth (useful for local development).
    jidou_api_key: str | None = None

    # Database
    database_url: str = "postgresql+asyncpg://jidou:jidou_dev_password@localhost:5432/jidou"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # TMDB API
    tmdb_api_key: str | None = None
    tmdb_base_url: str = "https://api.themoviedb.org/3"
    tmdb_rate_limit_per_second: float = Field(default=0.5, ge=0.1, le=2.0)
    tmdb_cache_ttl: int = Field(default=604_800, ge=3600)  # 7 days in seconds
    tmdb_cache_maxsize: int = Field(default=25_000, ge=1)
    # image.tmdb.org is a CDN, not the rate-limit-sensitive api.themoviedb.org
    # metadata API, so poster/backdrop fetches get their own, much looser
    # budget instead of competing with metadata calls for the same 1-per-2s
    # slot (see services/rate_limiter.py's image_rate_limiter).
    image_rate_limit_per_second: float = Field(default=5.0, ge=0.1, le=20.0)

    # Outbound RSS feed fetches (services/feed_fetch.py). One shared budget for
    # every feed host: fetches are user-triggered and cached, so a conservative
    # 1-per-2s default keeps us well clear of tracker abuse thresholds.
    feed_rate_limit_per_second: float = Field(default=0.5, ge=0.1, le=2.0)

    # Image cache — disk-backed proxy for TMDB poster/backdrop images so the
    # frontend never hotlinks image.tmdb.org directly (see api/routes/images.py).
    image_cache_backend: str = "disk"  # future: "garage" (self-hosted S3-compatible)
    image_cache_path: str = "/data/image-cache"
    image_cache_host_path: str = "/data/image-cache"
    # Whether the daily Celery beat purge task runs at all. When false, cached
    # images are kept indefinitely (image_cache_retention_days is ignored).
    image_cache_expiration_enabled: bool = True
    image_cache_retention_days: int = Field(default=180, ge=1)

    # CORS — stored as a plain string so pydantic-settings never attempts
    # JSON-parsing. Use the cors_origins property for the parsed list.
    allowed_origins: str = "http://localhost:3100"

    @property
    def cors_origins(self) -> list[str]:
        """Return ALLOWED_ORIGINS as a list, split on commas."""
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    # SFTP
    sftp_host: str | None = None
    sftp_port: int = 22
    sftp_username: str | None = None
    sftp_password: str | None = None
    sftp_key_path: str | None = None
    # Comma-separated remote paths to scan, e.g. "/downloads,/completed"
    sftp_remote_paths: str = "/"
    # Comma-separated remote paths (or subdirectories of a scanned path) whose
    # files are still discovered and downloaded — so they're never re-fetched —
    # but are never parsed, matched, or routed, e.g. documentaries, theatre
    # recordings, or workout videos mixed in with TV/movie downloads.
    sftp_noscan_paths: str = ""
    # Full remote path to the YaRSS2 config file managed by Jidou
    rss_config_remote_path: str | None = None
    # Shell commands run over SSH (exec, not SFTP) to bookend the RSS config
    # upload — stop the Deluge service before writing so its own autosave can't
    # clobber the new file, then restart so it reloads the config fresh.
    # Both are optional; when unset, the publish just uploads without touching
    # the service. Example: "systemctl stop deluged" / "systemctl start deluged".
    deluge_stop_command: str | None = None
    deluge_restart_command: str | None = None
    # Seconds to wait after the stop command before uploading, so the daemon has
    # actually exited (and released its own autosave lock) rather than just having
    # been sent a signal. And after uploading, before the restart command, so the
    # new file is fully flushed/closed on the remote side first.
    deluge_stop_delay_seconds: float = Field(default=10.0, ge=0.0)
    deluge_restart_delay_seconds: float = Field(default=2.0, ge=0.0)
    sftp_max_workers: int = Field(default=8, ge=1, le=32)
    sftp_max_retries: int = Field(default=3, ge=0)
    sftp_retry_delay: float = Field(default=1.0, ge=0.1)
    # A file can be left stuck in DOWNLOADING forever if the process crashes (or
    # the final status-commit itself fails) between marking it DOWNLOADING and
    # recording its outcome — see DownloadOrchestrator.run(). Any DOWNLOADING row
    # older than this is treated as abandoned and reclaimed by the next run.
    download_stale_downloading_seconds: int = Field(default=3600, ge=60)

    @property
    def sftp_remote_paths_list(self) -> list[str]:
        """Return SFTP_REMOTE_PATHS as a list, split on commas."""
        return [p.strip() for p in self.sftp_remote_paths.split(",") if p.strip()]

    @property
    def folder_scan_roots(self) -> list[str]:
        """Return the scan roots folder matching works below (``/`` when none are configured)."""
        return self.sftp_remote_paths_list or ["/"]

    @property
    def sftp_noscan_paths_list(self) -> list[str]:
        """Return SFTP_NOSCAN_PATHS as a list, split on commas."""
        return [p.strip() for p in self.sftp_noscan_paths.split(",") if p.strip()]

    # Local staging area for downloaded files awaiting parse/match/route
    local_staging_path: str = "/data/staging"

    # Container-side base paths — used by Python for file I/O and path construction.
    local_tv_path: str = "/data/media/tv"
    local_anime_path: str = "/data/media/anime"
    local_movie_path: str = "/data/media/movies"

    # Host-side equivalents — exposed to the UI so it can display paths the user
    # recognises instead of internal container paths.  Defaults match the container
    # paths so Linux/macOS deployments (where they are the same) need no extra config.
    local_tv_host_path: str = "/data/media/tv"
    local_anime_host_path: str = "/data/media/anime"
    local_movie_host_path: str = "/data/media/movies"

    # LLM
    llm_provider: str = "none"
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = ""
    llm_cache_ttl: int = Field(default=3600, ge=60)
    llm_timeout: float = Field(default=30.0, ge=1.0)
    llm_no_think: bool = True

    # Celery
    celery_broker_url: str | None = None
    celery_result_backend: str | None = None

    # Celery beat — scheduled task configuration.
    # Hours are comma-separated UTC hours (e.g. "2,14" fires at 02:00 and 14:00 UTC).
    # Set _ENABLED to true to activate the schedule; restart required to change.
    sync_schedule_enabled: bool = False
    sync_schedule_hours: str = "2"
    rss_import_schedule_enabled: bool = False
    rss_import_schedule_hours: str = "2"
    # Show metadata refresh: re-fetches TMDB-owned Show columns for a bounded
    # number of the stalest/most suspect shows per run (see
    # services/metadata_refresh_policy.py). On by default -- stale status
    # drives wrong RSS subscription recommendations. The _ENABLED, _HOURS and
    # _LIMIT_PER_RUN values are only the DEFAULTS: they can be changed on the
    # Settings page (Services tab), which takes precedence and needs no restart.
    show_metadata_refresh_schedule_enabled: bool = True
    show_metadata_refresh_schedule_hours: str = "4"
    show_metadata_refresh_limit_per_run: int = Field(default=10, ge=1, le=500)
    show_metadata_refresh_stale_days: int = Field(default=30, ge=1)
    show_metadata_refresh_airing_days: int = Field(default=7, ge=1)
    show_metadata_refresh_ended_days: int = Field(default=90, ge=1)
    show_metadata_refresh_lookback_years: int = Field(default=5, ge=1)

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        # Use Redis as Celery broker/backend if not explicitly set
        if self.celery_broker_url is None:
            self.celery_broker_url = self.redis_url
        if self.celery_result_backend is None:
            self.celery_result_backend = self.redis_url


# Module-level singleton
settings = Settings()
