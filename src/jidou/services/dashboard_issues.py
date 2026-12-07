"""Collects the issues shown in the Dashboard's "Needs attention" panel.

Each issue kind has one private collector. A kind switched off in Settings is
not collected at all (its field is ``None`` and none of its queries run). No
external service (TMDB, SFTP, LLM) is ever contacted.
"""

import logging
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jidou.config import settings
from jidou.models.downloaded_file import DownloadedFile, FileStatus
from jidou.models.episode import Episode
from jidou.models.orphan import OrphanedTrackingRecord
from jidou.models.show import Show
from jidou.models.task import BackgroundTask, TaskStatus
from jidou.schemas.issues_schema import (
    FailedTaskIssues,
    FileIssues,
    IssuesResponse,
    MissingEpisodeIssues,
    OrphanIssues,
    ScheduleIssues,
    ScheduleName,
    ServiceFailure,
    ServiceIssues,
    ShowIssues,
)
from jidou.services.data_quality import count_show_data_quality
from jidou.services.missing_episodes import aired_untracked_conditions
from jidou.services.settings_service import (
    ISSUES_FAILED_TASKS_ENABLED,
    ISSUES_FILES_ENABLED,
    ISSUES_MISSING_EPISODES_ENABLED,
    ISSUES_ORPHANS_ENABLED,
    ISSUES_SCHEDULES_ENABLED,
    ISSUES_SERVICES_ENABLED,
    ISSUES_SHOWS_ENABLED,
    METADATA_REFRESH_ENABLED,
    get_all_settings,
)
from jidou.services.system_health import get_cached_internal_health

logger = logging.getLogger(__name__)

#: A failed task counts as "recent" for this long.
FAILED_TASK_WINDOW: Final = timedelta(days=7)

# (response field, settings key, collector method name), in response order.
_KINDS: Final = (
    ("files", ISSUES_FILES_ENABLED, "_files"),
    ("shows", ISSUES_SHOWS_ENABLED, "_shows"),
    ("missing_episodes", ISSUES_MISSING_EPISODES_ENABLED, "_missing_episodes"),
    ("orphans", ISSUES_ORPHANS_ENABLED, "_orphans"),
    ("failed_tasks", ISSUES_FAILED_TASKS_ENABLED, "_failed_tasks"),
    ("services", ISSUES_SERVICES_ENABLED, "_services"),
    ("schedules", ISSUES_SCHEDULES_ENABLED, "_schedules"),
)


class DashboardIssues:
    """Computes the dashboard's issue counts for the enabled kinds."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        today: date | None = None,
        now: datetime | None = None,
    ) -> None:
        """Create the collector.

        Args:
            session: Active async SQLAlchemy session.
            today: The date "aired" is measured against; defaults to the server's today
                (as ``GET /api/shows`` does).
            now: The instant the failed-task window ends at; defaults to the current UTC time.
        """
        self._session = session
        self._today = today or date.today()
        self._now = now or datetime.now(UTC)
        self._values: dict[str, Any] = {}

    async def collect(self) -> IssuesResponse:
        """Collect every enabled issue kind.

        Returns:
            One entry per kind; ``None`` for a kind switched off in Settings.
        """
        self._values = await get_all_settings(self._session)
        collected: dict[str, Any] = {}
        for field, key, method in _KINDS:
            if not self._values[key]:
                continue
            collected[field] = await getattr(self, method)()
        logger.debug("dashboard issues collected kinds=%s", sorted(collected))
        return IssuesResponse(**collected)

    async def _files(self) -> FileIssues:
        """Count unmatched and errored files."""
        counts: dict[FileStatus, int] = {}
        for status in (FileStatus.UNMATCHED, FileStatus.ERROR):
            counts[status] = (
                await self._session.scalar(
                    select(func.count())
                    .select_from(DownloadedFile)
                    .where(DownloadedFile.status == status)
                )
                or 0
            )
        return FileIssues(unmatched=counts[FileStatus.UNMATCHED], errored=counts[FileStatus.ERROR])

    async def _shows(self) -> ShowIssues:
        """Count shows with data-quality problems."""
        dq = await count_show_data_quality(self._session)
        return ShowIssues(
            total=dq.total,
            no_path=dq.no_path,
            no_content_type=dq.no_content_type,
            no_episodes=dq.no_episodes,
        )

    async def _missing_episodes(self) -> MissingEpisodeIssues:
        """Count aired, untracked episodes of shows that track missing episodes."""
        row = (
            await self._session.execute(
                select(
                    func.count(Episode.id),
                    func.count(func.distinct(Episode.show_id)),
                )
                .select_from(Episode)
                .join(Show, Show.id == Episode.show_id)
                .where(
                    Show.track_missing_episodes.is_(True),
                    *aired_untracked_conditions(self._today),
                )
            )
        ).one()
        return MissingEpisodeIssues(episodes=row[0] or 0, shows=row[1] or 0)

    async def _orphans(self) -> OrphanIssues:
        """Count orphaned tracking records (every remaining row is unresolved)."""
        count = await self._session.scalar(select(func.count()).select_from(OrphanedTrackingRecord))
        return OrphanIssues(records=count or 0)

    async def _failed_tasks(self) -> FailedTaskIssues:
        """Count tasks that failed inside the window and find the latest."""
        failed_at = func.coalesce(BackgroundTask.completed_at, BackgroundTask.created_at)
        in_window = (
            BackgroundTask.status == TaskStatus.FAILED,
            failed_at >= self._now - FAILED_TASK_WINDOW,
        )
        count = await self._session.scalar(
            select(func.count()).select_from(BackgroundTask).where(*in_window)
        )
        latest = (
            await self._session.execute(
                select(BackgroundTask.task_type, failed_at.label("failed_at"))
                .where(*in_window)
                .order_by(failed_at.desc(), BackgroundTask.id.desc())
                .limit(1)
            )
        ).first()
        return FailedTaskIssues(
            count=count or 0,
            latest_type=latest[0] if latest else None,
            latest_at=latest[1] if latest else None,
        )

    async def _services(self) -> ServiceIssues:
        """List failing internal checks from the cached health result."""
        health = await get_cached_internal_health(self._session)
        failing = [
            ServiceFailure(name=name, error=result.get("error"))
            for name, result in health.services.items()
            if not result.get("ok")
        ]
        return ServiceIssues(failing=failing, checked_at=health.checked_at)

    async def _schedules(self) -> ScheduleIssues:
        """List the schedules that are switched off."""
        states: tuple[tuple[ScheduleName, bool], ...] = (
            ("sync", settings.sync_schedule_enabled),
            ("rss_import", settings.rss_import_schedule_enabled),
            ("metadata_refresh", bool(self._values[METADATA_REFRESH_ENABLED])),
        )
        return ScheduleIssues(off=[name for name, enabled in states if not enabled])
