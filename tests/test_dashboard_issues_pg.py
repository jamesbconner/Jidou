"""Dashboard issue definitions against a real PostgreSQL.

Skipped unless ``JIDOU_TEST_PG_URL`` names an asyncpg URL of a throwaway
database already migrated to ``alembic upgrade head``. Every test runs inside
one outer transaction that is rolled back afterwards.
"""

import itertools
import os
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from jidou.api.routes.shows import list_shows
from jidou.models.downloaded_file import DownloadedFile, FileStatus
from jidou.models.episode import Episode, TrackedSource
from jidou.models.orphan import OrphanedTrackingRecord
from jidou.models.show import Show
from jidou.models.task import BackgroundTask, TaskStatus
from jidou.services.dashboard_issues import DashboardIssues

_PG_URL = os.environ.get("JIDOU_TEST_PG_URL")

pytestmark = pytest.mark.skipif(
    not _PG_URL,
    reason="JIDOU_TEST_PG_URL is not set (needs a throwaway PostgreSQL migrated to head)",
)

_TODAY = date(2026, 12, 6)
_NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
_ids = itertools.count(900_000)


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    """Yield a session whose work is rolled back when the test ends."""
    assert _PG_URL is not None
    engine = create_async_engine(_PG_URL)
    async with engine.connect() as conn:
        outer = await conn.begin()
        db = AsyncSession(
            bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
        )
        try:
            yield db
        finally:
            await db.close()
            await outer.rollback()
    await engine.dispose()


def _show(title: str, *, track_missing: bool = True) -> Show:
    return Show(
        tmdb_id=next(_ids),
        title=title,
        media_type="tv",
        local_path=f"/lib/{title}",
        track_missing_episodes=track_missing,
    )


def _episode(
    show: Show, season: int, number: int, *, aired: bool, tracked: bool = False
) -> Episode:
    return Episode(
        show_id=show.id,
        tmdb_id=next(_ids),
        season_number=season,
        episode_number=number,
        name=f"S{season}E{number}",
        air_date=_TODAY - timedelta(days=1) if aired else _TODAY + timedelta(days=1),
        file_tracked=tracked,
    )


def _task(task_type: str, status: TaskStatus, *, created: datetime, completed: datetime | None):
    return BackgroundTask(
        celery_task_id=f"c-{next(_ids)}",
        task_type=task_type,
        status=status,
        created_at=created,
        completed_at=completed,
    )


async def test_files_counts_unmatched_and_error_separately(session: AsyncSession) -> None:
    before = (await DashboardIssues(session, today=_TODAY, now=_NOW)._files()).model_dump()
    for status in (FileStatus.UNMATCHED, FileStatus.UNMATCHED, FileStatus.ERROR, FileStatus.ROUTED):
        n = next(_ids)
        session.add(
            DownloadedFile(
                original_filename=f"f{n}", remote_path=f"/r/{n}", status=status, file_size=0
            )
        )
    await session.flush()

    after = await DashboardIssues(session, today=_TODAY, now=_NOW)._files()

    assert after.unmatched == before["unmatched"] + 2
    assert after.errored == before["errored"] + 1


async def test_missing_episodes_matches_shows_endpoint_predicate(session: AsyncSession) -> None:
    tracked_show = _show("Tracked Show")
    ignored_show = _show("Ignored Show", track_missing=False)
    session.add_all([tracked_show, ignored_show])
    await session.flush()
    session.add_all(
        [
            _episode(tracked_show, 1, 1, aired=True),  # missing
            _episode(tracked_show, 1, 2, aired=True),  # missing
            _episode(tracked_show, 1, 3, aired=True, tracked=True),  # has a file
            _episode(tracked_show, 1, 4, aired=False),  # not aired yet
            _episode(tracked_show, 0, 1, aired=True),  # Specials are excluded
            _episode(ignored_show, 1, 1, aired=True),  # show ignores missing eps
        ]
    )
    await session.flush()

    result = await DashboardIssues(session, today=_TODAY, now=_NOW)._missing_episodes()
    listed = await list_shows(
        limit=10_000, offset=0, sort="title_asc", today=_TODAY, db_session=session
    )

    assert result.episodes == sum(s.missing_episode_count for s in listed)
    mine = {s.title: s.missing_episode_count for s in listed}
    assert mine["Tracked Show"] == 2
    assert mine["Ignored Show"] == 0
    assert result.shows == sum(1 for s in listed if s.missing_episode_count > 0)


async def test_failed_tasks_window(session: AsyncSession) -> None:
    base = await DashboardIssues(session, today=_TODAY, now=_NOW)._failed_tasks()
    day = timedelta(days=1)
    session.add_all(
        [
            # completed_at drives the timestamp: inside the window.
            _task(
                "scan",
                TaskStatus.FAILED,
                created=_NOW - 20 * day,
                completed=_NOW - 6 * day - timedelta(hours=1),
            ),
            # Just outside the window.
            _task(
                "old",
                TaskStatus.FAILED,
                created=_NOW - 9 * day,
                completed=_NOW - 7 * day - timedelta(hours=1),
            ),
            # No completed_at: created_at is used (inside).
            _task("sync", TaskStatus.FAILED, created=_NOW - 2 * day, completed=None),
            # Cancelled and completed tasks never count.
            _task("cancelled", TaskStatus.CANCELLED, created=_NOW - day, completed=_NOW - day),
            _task("done", TaskStatus.COMPLETED, created=_NOW - day, completed=_NOW - day),
        ]
    )
    await session.flush()

    result = await DashboardIssues(session, today=_TODAY, now=_NOW)._failed_tasks()

    assert result.count == base.count + 2
    assert result.latest_type == "sync"
    assert result.latest_at == _NOW - 2 * day


async def test_failed_task_exactly_at_boundary_counts(session: AsyncSession) -> None:
    base = await DashboardIssues(session, today=_TODAY, now=_NOW)._failed_tasks()
    session.add(
        _task(
            "edge",
            TaskStatus.FAILED,
            created=_NOW - timedelta(days=8),
            completed=_NOW - timedelta(days=7),
        )
    )
    await session.flush()

    result = await DashboardIssues(session, today=_TODAY, now=_NOW)._failed_tasks()

    assert result.count == base.count + 1


async def test_orphans_counts_all_rows(session: AsyncSession) -> None:
    before = (await DashboardIssues(session, today=_TODAY, now=_NOW)._orphans()).records
    show = _show("Orphan Show")
    session.add(show)
    await session.flush()
    session.add_all(
        [
            OrphanedTrackingRecord(
                show_id=show.id,
                tracked_filename=f"f{i}.mkv",
                tracked_source=TrackedSource.IMPORT,
                old_season_number=1,
                old_episode_number=i,
            )
            for i in range(3)
        ]
    )
    await session.flush()

    result = await DashboardIssues(session, today=_TODAY, now=_NOW)._orphans()

    assert result.records == before + 3
