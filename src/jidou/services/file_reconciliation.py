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
from jidou.services.media_boundary import MediaBoundary
from jidou.services.path_transport import decode_path_bytes
from jidou.services.synthetic_file import SYNTHETIC_IMPORT_SCHEME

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


async def reconcile_local_file_existence(
    db_session: AsyncSession, show_id: int
) -> ReconciliationResult:
    """Sync ``downloaded_files.status`` for a show against on-disk reality.

    Flags rows whose ``local_path`` no longer exists as ``FileStatus.MISSING``,
    and restores previously-flagged rows to ``unmatched``/``matched`` if their
    file has reappeared at the same path. Skips rows in an in-flight pipeline
    status, where ``local_path`` may be unset or only a transient staging path.

    Also skips synthetic-import rows (``remote_path`` starting with
    ``synthetic-import://``) entirely: these record a file bulk path-import
    or "Enter file path" linked after the fact, sometimes using the host's
    own filesystem path (e.g. a Windows drive letter) rather than a path
    visible inside this container — there's no way to tell the two apart
    from the stored string alone, so treating either as verifiable risks
    flagging perfectly valid tracked files as missing.

    Args:
        db_session: DB session (injected).
        show_id: Show whose files should be reconciled.

    Returns:
        Counts of rows newly marked missing and rows restored.
    """
    stmt = select(DownloadedFile).where(
        DownloadedFile.show_id == show_id,
        DownloadedFile.local_path.is_not(None),
        DownloadedFile.status.not_in(_IN_FLIGHT_STATUSES),
        ~DownloadedFile.remote_path.like(f"{SYNTHETIC_IMPORT_SCHEME}%"),
    )
    rows = list((await db_session.execute(stmt)).scalars().all())
    if not rows:
        return ReconciliationResult(marked_missing=0, restored=0)

    paths = [row.local_path for row in rows if row.local_path is not None]
    boundary = MediaBoundary.from_settings(settings)
    present = await asyncio.to_thread(_paths_present, paths, boundary)

    marked_missing = 0
    restored = 0
    for row, exists in zip(rows, present, strict=True):
        # A row outside the media folders can't be checked, so it is left as is.
        if exists is None:
            continue
        if not exists and row.status != FileStatus.MISSING:
            row.status = FileStatus.MISSING
            marked_missing += 1
        elif exists and row.status == FileStatus.MISSING:
            row.status = FileStatus.MATCHED if row.episode_id is not None else FileStatus.UNMATCHED
            restored += 1

    if marked_missing or restored:
        await db_session.commit()
        logger.info(
            "file_reconciliation.completed",
            extra={"show_id": show_id, "marked_missing": marked_missing, "restored": restored},
        )

    return ReconciliationResult(marked_missing=marked_missing, restored=restored)
