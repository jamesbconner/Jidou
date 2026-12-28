"""Find the file an episode already has, so a second copy can be flagged (decision D33)."""

import logging
from typing import Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jidou.models.downloaded_file import DownloadedFile, FileStatus
from jidou.services.synthetic_file import SYNTHETIC_IMPORT_SCHEME

logger = logging.getLogger(__name__)

# Statuses in which a file counts as already covering its episode: matched and
# on its way to (or already in) the library.
SETTLED_STATUSES: Final = (FileStatus.MATCHED, FileStatus.ROUTING, FileStatus.ROUTED)


async def find_duplicate_original(
    session: AsyncSession, *, episode_id: int, file_id: int
) -> DownloadedFile | None:
    """Return the file that already covers *episode_id*, other than *file_id*.

    Only real downloads count: synthetic-import rows (``remote_path`` under
    ``SYNTHETIC_IMPORT_SCHEME``) record a file that was imported in place, not
    a second copy, so they are skipped. The file itself is excluded so a
    re-parse against its own earlier link never flags it as its own
    duplicate. When several files qualify, the lowest id (the earliest row)
    is returned, so the choice is deterministic.

    Args:
        session: Active async SQLAlchemy session.
        episode_id: The episode the file is being linked to.
        file_id: The file being linked (excluded from the search).

    Returns:
        The earliest other non-synthetic MATCHED/ROUTING/ROUTED file linked
        to the episode, or None.
    """
    stmt = (
        select(DownloadedFile)
        .where(
            DownloadedFile.episode_id == episode_id,
            DownloadedFile.status.in_(SETTLED_STATUSES),
            DownloadedFile.id != file_id,
            # A copy of this file cannot also be its original.
            DownloadedFile.duplicate_of_file_id.is_distinct_from(file_id),
            ~DownloadedFile.remote_path.like(f"{SYNTHETIC_IMPORT_SCHEME}%"),
        )
        .order_by(DownloadedFile.id)
        .limit(1)
    )
    return (await session.execute(stmt)).scalars().first()


async def set_duplicate_flag(
    session: AsyncSession, file: DownloadedFile, episode_id: int
) -> DownloadedFile | None:
    """Record on *file* whether another file already covers *episode_id*.

    Args:
        session: Active async SQLAlchemy session.
        file: The file being linked (mutated in place).
        episode_id: The episode it is being linked to.

    Returns:
        The file it duplicates, or None.
    """
    original = await find_duplicate_original(session, episode_id=episode_id, file_id=file.id)
    file.duplicate_of_file_id = original.id if original is not None else None
    if original is not None:
        logger.warning(
            "Duplicate file id=%s for episode id=%d (original file id=%d)",
            file.id,
            episode_id,
            original.id,
        )
    return original


async def only_missing_files_hold(session: AsyncSession, episode_id: int) -> bool:
    """Whether every file linked to *episode_id* is gone, so a replacement is free to take it.

    Args:
        session: Active async SQLAlchemy session.
        episode_id: The episode to check.

    Returns:
        True when the episode has at least one linked file and all are MISSING.
        False for one tracked by filename alone, which cannot be checked.
    """
    stmt = select(DownloadedFile.status).where(DownloadedFile.episode_id == episode_id)
    statuses = (await session.execute(stmt)).scalars().all()
    return bool(statuses) and all(status == FileStatus.MISSING for status in statuses)
