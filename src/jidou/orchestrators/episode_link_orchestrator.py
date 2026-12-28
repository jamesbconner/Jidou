"""Link a file already in a show's folder to an episode, filing it where it belongs."""

import asyncio
import logging
import os
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jidou.models.downloaded_file import DownloadedFile, FileStatus, MatchedBy
from jidou.models.episode import Episode
from jidou.models.show import Show
from jidou.services.episode_tracking import dismiss_orphans_for_file, mark_episode_tracked
from jidou.services.file_move import move_file
from jidou.services.file_path_lookup import PathIndex
from jidou.services.library_layout import final_path_for, unique_destination
from jidou.services.log_safety import one_line
from jidou.services.media_boundary import MediaBoundary
from jidou.services.path_containment import is_within_directory
from jidou.services.path_transport import (
    decode_path_bytes,
    decode_path_bytes_for_display,
    encode_path_bytes,
)
from jidou.services.synthetic_file import (
    create_synthetic_import_file,
    is_synthetic_remote_path,
    synthetic_remote_path,
)

logger = logging.getLogger(__name__)

BUSY_STATUSES = frozenset(
    {FileStatus.DISCOVERED, FileStatus.DOWNLOADING, FileStatus.PENDING, FileStatus.ROUTING}
)
"""Statuses in which the pipeline owns a file, so it must not be linked by hand."""


def _loggable(path: Path) -> str:
    """One-line form of *path* that is safe to log even with non-UTF-8 bytes."""
    return one_line(decode_path_bytes_for_display(encode_path_bytes(str(path))))


class EpisodeLinkError(Exception):
    """The file could not be linked; the message is safe to show the user."""


class EpisodeLinkOrchestrator:
    """Move a file into its episode's season folder and record the link.

    Args:
        session: Active async SQLAlchemy session. The caller commits.
        boundary: The folders files may be moved within.
    """

    def __init__(self, session: AsyncSession, boundary: MediaBoundary) -> None:
        self.session = session
        self.boundary = boundary

    async def link(self, show: Show, ep: Episode, path: str) -> str:
        """Link the file at *path* to *ep*.

        An existing unlinked row for the file is reused; otherwise a
        synthetic-import row is created. A file that already backs another
        episode (a double episode) is left where it is.

        Args:
            show: The episode's show; ``local_path`` must be set.
            ep: The untracked episode to link.
            path: The file's path, possibly percent-encoded, already checked
                to exist inside ``show.local_path``.

        Returns:
            The ``remote_path`` of the row now linking the file.

        Raises:
            EpisodeLinkError: The file belongs to another show, is being
                processed, or could not be moved.
        """
        rows = await self._rows_at(show.id, path)
        if any(row.show_id not in (None, show.id) for row in rows):
            raise EpisodeLinkError("This file is already linked to a different show.")
        if any(row.status in BUSY_STATUSES for row in rows):
            raise EpisodeLinkError("This file is still being processed; try again shortly.")

        shared = any(row.episode_id not in (None, ep.id) for row in rows)
        if shared:
            await self._delete_synthetic([row for row in rows if row.episode_id is None])
            remote_path = await self._create_synthetic(show, ep, path)
            logger.info("Linked a shared file to episode id=%d (show id=%d)", ep.id, show.id)
            return remote_path

        final = await self._file_away(show, ep, path)
        real = next((r for r in rows if not is_synthetic_remote_path(r.remote_path)), None)
        await self._delete_synthetic(rows)
        if real is None:
            remote_path = await self._create_synthetic(show, ep, final)
        else:
            await self._relink(real, show, ep, final)
            remote_path = real.remote_path
        logger.info("Linked a file to episode id=%d (show id=%d)", ep.id, show.id)
        return remote_path

    async def _delete_synthetic(self, rows: list[DownloadedFile]) -> None:
        for row in rows:
            if is_synthetic_remote_path(row.remote_path):
                await self.session.delete(row)
        await self.session.flush()

    async def _rows_at(self, show_id: int, path: str) -> list[DownloadedFile]:
        stmt = select(DownloadedFile).where(DownloadedFile.local_path.is_not(None))
        rows = (await self.session.execute(stmt)).scalars().all()
        return PathIndex(rows, show_id).matching(path)

    async def _file_away(self, show: Show, ep: Episode, path: str) -> str:
        """Move *path* into the season folder of *ep* and return where it is now."""
        if show.local_path is None:
            return path
        root = os.path.abspath(show.local_path)
        full = os.path.abspath(decode_path_bytes(path))
        # The text check keeps the path under the show folder; the resolved
        # check stops a folder link on the way from leading out of it.
        if not full.startswith(os.path.join(root, "")) or not is_within_directory(full, root):
            logger.warning(
                "Not moving a file reached from outside the show folder (show id=%d)", show.id
            )
            return path
        source = Path(full)
        if source.is_symlink():
            # Moving a relative link would break it.
            return path
        try:
            moved = await asyncio.to_thread(self._move, source, root, ep.season_number)
        except OSError as exc:
            logger.error("Could not move %s into its season folder: %s", _loggable(source), exc)
            raise EpisodeLinkError(
                "Could not move the file into its season folder; see the API log."
            ) from exc
        return path if moved is None else encode_path_bytes(str(moved))

    def _move(self, source: Path, show_dir: str, season: int) -> Path | None:
        """Blocking part of :meth:`_file_away`; None when already in place."""
        dest = final_path_for(show_dir, season, source.name)
        if dest.exists() and source.samefile(dest):
            return None
        dest = unique_destination(dest, None)
        if not self.boundary.in_library(str(dest)):
            raise EpisodeLinkError("Destination is outside the configured library folders")
        delete_error = move_file(source, dest)
        if delete_error is None:
            logger.info("Moved %s → %s", _loggable(source), _loggable(dest))
        else:
            logger.warning(
                "Moved %s → %s, but could not remove the original "
                "(likely no delete permission): %s",
                _loggable(source),
                _loggable(dest),
                delete_error,
            )
        return dest

    async def _create_synthetic(self, show: Show, ep: Episode, path: str) -> str:
        mark_episode_tracked(ep, path, "import")
        await create_synthetic_import_file(
            self.session,
            show.id,
            ep.id,
            path,
            parsed_season=ep.season_number,
            parsed_episode=ep.episode_number,
        )
        return synthetic_remote_path(path)

    async def _relink(self, file: DownloadedFile, show: Show, ep: Episode, path: str) -> None:
        file.show_id = show.id
        file.episode_id = ep.id
        file.parsed_season = ep.season_number
        file.parsed_episode = ep.episode_number
        file.local_path = path
        file.status = FileStatus.ROUTED
        file.matched_by = MatchedBy.MANUAL
        file.error_message = None
        file.duplicate_of_file_id = None
        await dismiss_orphans_for_file(self.session, file.id)
        mark_episode_tracked(ep, path, "match")
