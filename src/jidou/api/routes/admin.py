"""API routes for admin operations: stats, cache, health."""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jidou import __version__
from jidou.database import get_session
from jidou.models.downloaded_file import DownloadedFile
from jidou.models.episode import Episode
from jidou.models.show import Show
from jidou.models.task import BackgroundTask
from jidou.models.watchlist import WatchlistEntry
from jidou.schemas.admin_schema import StatsResponse
from jidou.schemas.issues_schema import IssuesResponse
from jidou.services.dashboard_issues import DashboardIssues
from jidou.services.data_quality import count_show_data_quality
from jidou.services.system_health import run_internal_checks

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])

_NEEDS_ATTENTION = ("unmatched", "error")


@router.get("/stats", response_model=StatsResponse)
async def get_stats(
    db_session: AsyncSession = Depends(get_session),  # noqa: B008
) -> StatsResponse:
    """Return dashboard statistics.

    Args:
        db_session: DB session (injected).

    Returns:
        Labelled counts for the dashboard stat cards.
    """
    now = datetime.now(UTC)

    episodes_tracked = await db_session.scalar(
        select(func.count()).select_from(Episode).where(Episode.file_tracked.is_(True))
    )
    episodes_total = await db_session.scalar(select(func.count()).select_from(Episode))

    files_needs_attention = await db_session.scalar(
        select(func.count())
        .select_from(DownloadedFile)
        .where(DownloadedFile.status.in_(_NEEDS_ATTENTION))
    )

    # Use UTC calendar-day boundaries so stat cards align with the bar chart.
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    files_added_1d = await db_session.scalar(
        select(func.count()).select_from(Episode).where(Episode.file_tracked_at >= today_start)
    )
    files_added_7d = await db_session.scalar(
        select(func.count())
        .select_from(Episode)
        .where(Episode.file_tracked_at >= today_start - timedelta(days=6))
    )
    files_added_30d = await db_session.scalar(
        select(func.count())
        .select_from(Episode)
        .where(Episode.file_tracked_at >= today_start - timedelta(days=29))
    )

    shows = await db_session.scalar(select(func.count()).select_from(Show))
    watchlist = await db_session.scalar(select(func.count()).select_from(WatchlistEntry))
    background_tasks = await db_session.scalar(select(func.count()).select_from(BackgroundTask))

    dq = await count_show_data_quality(db_session)

    return StatsResponse(
        shows=shows or 0,
        episodes_tracked=episodes_tracked or 0,
        episodes_total=episodes_total or 0,
        files_needs_attention=files_needs_attention or 0,
        files_added_1d=files_added_1d or 0,
        files_added_7d=files_added_7d or 0,
        files_added_30d=files_added_30d or 0,
        watchlist=watchlist or 0,
        background_tasks=background_tasks or 0,
        dq_total=dq.total,
        dq_no_path=dq.no_path,
        dq_no_content_type=dq.no_content_type,
        dq_no_episodes=dq.no_episodes,
        dq_orphan=dq.orphan,
    )


@router.get("/issues", response_model=IssuesResponse)
async def get_issues(
    db_session: AsyncSession = Depends(get_session),  # noqa: B008
) -> IssuesResponse:
    """Return the issues that need attention, for the dashboard panel.

    A kind switched off in Settings > Features is ``null`` and is not computed.
    No external service is contacted; internal health is cached for about 60 s.

    Args:
        db_session: DB session (injected).

    Returns:
        Counts per issue kind.
    """
    return await DashboardIssues(db_session).collect()


@router.get("/stats/files-timeline")
async def get_files_timeline(
    db_session: AsyncSession = Depends(get_session),  # noqa: B008
) -> list[dict[str, Any]]:
    """Return daily file counts for the past 30 days.

    Args:
        db_session: DB session (injected).

    Returns:
        List of ``{"date": "YYYY-MM-DD", "count": N}`` ordered ascending by date.
    """
    # Start of day 29 days ago UTC — aligns with the 30 calendar-day window the frontend builds.
    today_utc = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff = today_utc - timedelta(days=29)

    # func.timezone converts TIMESTAMPTZ to a UTC TIMESTAMP before DATE cast,
    # so bucketing is always UTC regardless of the DB session timezone.
    utc_day = cast(func.timezone("UTC", Episode.file_tracked_at), Date)
    stmt = (
        select(utc_day.label("day"), func.count().label("count"))
        .where(Episode.file_tracked_at >= cutoff)
        .group_by(utc_day)
        .order_by(utc_day)
    )
    rows = (await db_session.execute(stmt)).all()
    return [{"date": str(row.day), "count": row.count} for row in rows]


@router.get("/stats/pipeline-status")
async def get_pipeline_status(
    db_session: AsyncSession = Depends(get_session),  # noqa: B008
) -> list[dict[str, Any]]:
    """Return current file counts grouped by pipeline status.

    Args:
        db_session: DB session (injected).

    Returns:
        List of ``{"status": str, "count": N}`` ordered by count descending.
    """
    stmt = (
        select(DownloadedFile.status.label("status"), func.count().label("count"))
        .group_by(DownloadedFile.status)
        .order_by(func.count().desc())
    )
    rows = (await db_session.execute(stmt)).all()
    return [{"status": row.status, "count": row.count} for row in rows]


@router.get("/cache")
async def get_cache() -> dict[str, Any]:
    """Inspect the shared Redis-backed TMDB response cache.

    Returns:
        Dictionary with current entry count, configured capacity and TTL,
        and a list of active entries with their TMDB endpoint labels.
    """
    from jidou.services.cache import cache

    return await cache.stats()


@router.post("/cache/flush")
async def flush_cache() -> dict[str, Any]:
    """Flush the shared Redis-backed TMDB response cache.

    Returns:
        ``{"ok": True, "cleared": N}`` where N is the number of entries removed.
    """
    from jidou.services.cache import cache

    count = await cache.flush()

    logger.info("Admin: flushed %d cache entries", count)
    return {"ok": True, "cleared": count}


@router.get("/health")
async def system_health(
    db_session: AsyncSession = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    """Run a comprehensive system health check.

    Checks the database, Redis (required: unreachable or unconfigured is
    unhealthy), Celery worker liveness, and TMDB/SFTP/LLM configuration
    presence. Each check reports ``ok`` and, where applicable, ``latency_ms``
    and an optional ``error`` field.

    Args:
        db_session: DB session (injected).

    Returns:
        Dictionary with an overall ``healthy`` flag, the running application
        ``version``, and per-service results.
    """
    services = await run_internal_checks(db_session)
    overall = all(v.get("ok") for v in services.values())
    return {"healthy": overall, "version": __version__, "services": services}
