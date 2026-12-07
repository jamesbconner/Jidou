"""Show data-quality counts shared by the stats and issues endpoints."""

from dataclasses import dataclass

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from jidou.models.downloaded_file import DownloadedFile
from jidou.models.episode import Episode
from jidou.models.show import Show


@dataclass(frozen=True, slots=True)
class ShowDataQuality:
    """Counts of shows with each kind of data-quality problem.

    Attributes:
        total: Unique shows with any of path, content type or episode problems.
        no_path: Shows with no local path.
        no_content_type: Shows with no content type.
        no_episodes: Non-movie shows with no episodes.
        orphan: TV/anime shows with neither episodes nor files (subset of ``no_episodes``).
    """

    total: int
    no_path: int
    no_content_type: int
    no_episodes: int
    orphan: int


async def count_show_data_quality(session: AsyncSession) -> ShowDataQuality:
    """Count shows with data-quality problems.

    Mirrors the checks on the Shows > Data Quality tab.

    Args:
        session: Active async SQLAlchemy session.

    Returns:
        The per-check counts; a query that yields ``None`` counts as 0.
    """
    ep_count_sq = (
        select(func.count(Episode.id))
        .where(Episode.show_id == Show.id)
        .correlate(Show)
        .scalar_subquery()
    )
    file_count_sq = (
        select(func.count(DownloadedFile.id))
        .where(DownloadedFile.show_id == Show.id)
        .correlate(Show)
        .scalar_subquery()
    )

    no_path = await session.scalar(
        select(func.count()).select_from(Show).where(Show.local_path.is_(None))
    )
    no_content_type = await session.scalar(
        select(func.count()).select_from(Show).where(Show.content_type.is_(None))
    )
    no_episodes = await session.scalar(
        select(func.count()).select_from(Show).where(Show.media_type != "movie", ep_count_sq == 0)
    )
    orphan = await session.scalar(
        select(func.count())
        .select_from(Show)
        .where(
            Show.media_type != "movie",
            or_(Show.media_type == "tv", Show.content_type == "anime"),
            ep_count_sq == 0,
            file_count_sq == 0,
        )
    )
    # Orphan is a subset of no_episodes, so it adds no new shows to the union.
    total = await session.scalar(
        select(func.count())
        .select_from(Show)
        .where(
            or_(
                Show.local_path.is_(None),
                Show.content_type.is_(None),
                and_(Show.media_type != "movie", ep_count_sq == 0),
            )
        )
    )
    return ShowDataQuality(
        total=total or 0,
        no_path=no_path or 0,
        no_content_type=no_content_type or 0,
        no_episodes=no_episodes or 0,
        orphan=orphan or 0,
    )
