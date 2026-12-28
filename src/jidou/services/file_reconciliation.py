"""Reconcile ``downloaded_files`` rows against what actually exists on disk."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jidou.config import settings
from jidou.models.downloaded_file import DownloadedFile, FileStatus
from jidou.models.show import Show
from jidou.services.media_boundary import MediaBoundary
from jidou.services.path_parser import resolve_show_root
from jidou.services.path_transport import decode_path_bytes
from jidou.services.synthetic_file import is_synthetic_remote_path

logger = logging.getLogger(__name__)

# Statuses reflecting a file mid-pipeline, where local_path may be unset or
# still a transient staging path — never worth an existence check.
_IN_FLIGHT_STATUSES = frozenset(
    {
        FileStatus.DISCOVERED,
        FileStatus.DOWNLOADING,
        FileStatus.PENDING,
        FileStatus.ROUTING,
    }
)


@dataclass(frozen=True)
class ReconciliationResult:
    """Outcome of a single :func:`reconcile_local_file_existence` pass."""

    marked_missing: int
    restored: int


def _paths_present(paths: list[str], boundary: MediaBoundary) -> list[bool | None]:
    """Synchronously check which of *paths* are real files. Run off the event loop.

    A path outside the media folders is not touched and yields ``None``. Both
    that check and the existence check hit the filesystem, so both live here.

    ``local_path`` is stored in its JSON/DB-safe encoded transport form (see
    ``path_transport.py`` — literal ``%`` becomes ``%25``, non-UTF-8 bytes are
    escaped), so it must be decoded back to the exact on-disk bytes before
    ``Path.is_file()`` — same as ``link-file`` and ``RouteOrchestrator`` do —
    or an encoded-but-present file would be misreported as gone.
    """
    return [
        Path(path).is_file() if boundary.in_media(path) else None
        for path in map(decode_path_bytes, paths)
    ]


def _available_show_root(show: Show | None, boundary: MediaBoundary) -> Path | None:
    """Return the show's folder if it can be reached now. Run off the event loop.

    Args:
        show: The show being reconciled.
        boundary: The media folders.

    Returns:
        The folder, or None when the show has none or it is not there (for
        example because a network share is not mounted).
    """
    if show is None or not show.local_path or not boundary.in_library(show.local_path):
        return None
    return resolve_show_root(show.local_path, boundary.in_library_path)


def _checkable(row: DownloadedFile, roots: tuple[Path, ...]) -> bool:
    """Whether *row*'s stored path can be trusted to be one this process can see.

    An imported record may hold the host's own path (e.g. a Windows drive
    letter) rather than one visible in this container, so it is only checked
    when its path is inside the show's folder.
    """
    if row.local_path is None:
        return False
    if not is_synthetic_remote_path(row.remote_path):
        return True
    path = Path(decode_path_bytes(row.local_path))
    return any(path.is_relative_to(root) for root in roots)


def _in_library(paths: list[str], boundary: MediaBoundary) -> list[bool]:
    """Which of *paths* are in a library folder. Hits disk, so run off the event loop."""
    return [boundary.in_library(decode_path_bytes(path)) for path in paths]


def _restored_status(row: DownloadedFile, *, is_movie: bool, in_library: bool) -> FileStatus:
    """Status for a missing file that is back: routed when it sits in the library."""
    linked = row.episode_id is not None or is_movie
    if in_library and (linked or is_synthetic_remote_path(row.remote_path)):
        return FileStatus.ROUTED
    return FileStatus.MATCHED if row.episode_id is not None else FileStatus.UNMATCHED


async def reconcile_local_file_existence(
    db_session: AsyncSession, show_id: int
) -> ReconciliationResult:
    """Sync ``downloaded_files.status`` for a show against on-disk reality.

    Flags rows whose ``local_path`` no longer exists as ``FileStatus.MISSING``,
    and restores previously-flagged rows whose file has reappeared: to
    ``routed`` when it is in the library, else to ``matched``/``unmatched``.
    Skips rows in an in-flight pipeline status, where ``local_path`` may be
    unset or only a transient staging path, and imported records whose path is
    outside the show's folder (see :func:`_checkable`).

    Nothing is changed when the show's folder is not there, since that usually
    means a share is not mounted rather than that every file is gone. Episode
    tracking is never cleared here.

    Args:
        db_session: DB session (injected).
        show_id: Show whose files should be reconciled.

    Returns:
        Counts of rows newly marked missing and rows restored.
    """
    nothing = ReconciliationResult(marked_missing=0, restored=0)
    show = await db_session.get(Show, show_id)
    boundary = MediaBoundary.from_settings(settings)
    root = await asyncio.to_thread(_available_show_root, show, boundary)
    if show is None or root is None:
        logger.warning(
            "file_reconciliation.skipped: show folder unavailable", extra={"show_id": int(show_id)}
        )
        return nothing

    stmt = select(DownloadedFile).where(
        DownloadedFile.show_id == show_id,
        DownloadedFile.local_path.is_not(None),
        DownloadedFile.status.not_in(_IN_FLIGHT_STATUSES),
    )
    roots = (root, Path(str(show.local_path)))
    rows = [
        row for row in (await db_session.execute(stmt)).scalars().all() if _checkable(row, roots)
    ]
    if not rows:
        return nothing

    paths = [row.local_path for row in rows if row.local_path is not None]
    present = await asyncio.to_thread(_paths_present, paths, boundary)

    is_movie = (show.content_type or show.media_type) == "movie"
    # A row outside the media folders can't be checked (None), so it is left as is.
    checked = list(zip(rows, present, strict=True))
    gone = [row for row, exists in checked if exists is False and row.status != FileStatus.MISSING]
    back = [row for row, exists in checked if exists and row.status == FileStatus.MISSING]
    inside = await asyncio.to_thread(_in_library, [str(row.local_path) for row in back], boundary)

    for row in gone:
        row.status = FileStatus.MISSING
    for row, in_library in zip(back, inside, strict=True):
        row.status = _restored_status(row, is_movie=is_movie, in_library=in_library)
    marked_missing, restored = len(gone), len(back)

    if marked_missing or restored:
        await db_session.commit()
        logger.info(
            "file_reconciliation.completed",
            extra={"show_id": show_id, "marked_missing": marked_missing, "restored": restored},
        )

    return ReconciliationResult(marked_missing=marked_missing, restored=restored)
