"""Orchestrator for routing MATCHED files from staging to their final local paths."""

import logging
from collections import Counter
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jidou.models.downloaded_file import DownloadedFile, FileStatus
from jidou.models.episode import Episode
from jidou.models.show import Show
from jidou.orchestrators._events import EventSink
from jidou.services.callbacks import OnEvent, OnProgress
from jidou.services.episode_lookup import resolve_episode
from jidou.services.episode_tracking import (
    dismiss_orphans_for_file,
    mark_episode_tracked,
    missing_episode_message,
)
from jidou.services.file_move import move_file
from jidou.services.library_layout import final_path_for, unique_destination
from jidou.services.media_boundary import MediaBoundary
from jidou.services.path_transport import decode_path_bytes

logger = logging.getLogger(__name__)


@dataclass
class RouteResult:
    """Result of a batch file-routing operation."""

    files_routed: int
    files_failed: int
    dry_run: bool


class RouteOutcome(Enum):
    """How routing one file ended, as tallied by :meth:`RouteOrchestrator.run`."""

    ROUTED = auto()  # moved, already in place, or (dry run) would be routed
    FAILED = auto()
    HELD = auto()  # no episode, so not moved: counted as neither routed nor failed
    SKIPPED_NO_COMMIT = auto()  # dry-run skip: counted nowhere, nothing committed
    # Marked ROUTED, then a later step (tracking, retry commit) raised. The batch
    # result has always counted such a file as both routed and failed; kept as is.
    ROUTED_THEN_FAILED = auto()


class RouteOrchestrator:
    """Move MATCHED files from the staging area to their final local paths.

    Each file's destination is computed from ``show.local_path``,
    ``file.parsed_season``, and ``file.original_filename``.

    Args:
        session: Active async SQLAlchemy session.
        boundary: The folders files may be moved from and to.
    """

    def __init__(self, session: AsyncSession, boundary: MediaBoundary) -> None:
        self.session = session
        self.boundary = boundary

    async def _find_episode(self, file: DownloadedFile, show_id: int) -> Episode | None:
        """Return the file's episode without changing anything.

        The stored link wins; otherwise the parsed numbers are looked up, which
        covers manual matches and anime with no season (absolute number, then
        Season 1).

        Args:
            file: The file being routed.
            show_id: Show to search within when resolving by parsed numbers.

        Returns:
            The episode, or None when there is none.
        """
        if file.episode_id is not None:
            return await self.session.get(Episode, file.episode_id)
        if file.parsed_episode is None:
            return None
        return await resolve_episode(self.session, show_id, file.parsed_season, file.parsed_episode)

    async def _update_episode_tracking(self, file: DownloadedFile, show_id: int) -> None:
        """Set the routed file's episode as tracked, writing back ``file.episode_id``.

        Args:
            file: The just-routed DownloadedFile (episode_id may be None).
            show_id: Show to search within when resolving by parsed numbers.
        """
        ep = await self._find_episode(file, show_id)
        if ep is None:
            logger.warning(
                "Cannot track episode for file id=%d (%r): "
                "episode_id=%s parsed_season=%s parsed_episode=%s — "
                "no matching episode row found (show_id=%d)",
                file.id,
                file.original_filename,
                file.episode_id,
                file.parsed_season,
                file.parsed_episode,
                show_id,
            )
            return

        if file.episode_id is None:
            file.episode_id = ep.id
            await dismiss_orphans_for_file(self.session, file.id)
        # local_path is already the final routed path by this point (set by
        # _mark_routed() before this is called) — falling back to
        # original_filename only covers the case where routing left it unset.
        mark_episode_tracked(ep, file.local_path or file.original_filename, "match")

    async def _hold(
        self, file: DownloadedFile, show: Show, *, dry_run: bool, sink: EventSink
    ) -> RouteOutcome:
        """Leave a file with no episode where it is, as UNMATCHED.

        Args:
            file: The file to hold.
            show: Its show.
            dry_run: When True nothing is written or committed.
            sink: Event sink for the warning.

        Returns:
            ``HELD``.
        """
        reason = missing_episode_message(file, show.title)
        logger.warning("Holding file id=%d (show id=%d): %s", file.id, show.id, reason)
        await sink(
            "warn",
            f"Held {file.original_filename!r}: {reason}",
            {"file_id": file.id, "show_id": show.id},
        )
        if not dry_run:
            file.status = FileStatus.UNMATCHED
            file.error_message = reason
            await self.session.flush()
            await self.session.commit()
        return RouteOutcome.HELD

    @staticmethod
    def _already_moved(file: DownloadedFile) -> bool:
        """Whether an interrupted route left nothing at the source to hold back."""
        if file.status != FileStatus.ROUTING or file.local_path is None:
            return False
        return not Path(decode_path_bytes(file.local_path)).exists()

    async def _mark_routed(self, file: DownloadedFile, dest: Path | None, show_id: int) -> None:
        """Record a successful route and set the episode as tracked.

        Args:
            file: The routed file.
            dest: Final path to store as ``local_path``. ``None`` leaves
                ``local_path`` as it is (the file was already at its destination, and it
                may hold the percent-encoded form, which must not be rewritten).
            show_id: Show to search within when resolving the episode.
        """
        if dest is not None:
            file.local_path = str(dest)
        file.status = FileStatus.ROUTED
        file.error_message = None
        await self._update_episode_tracking(file, show_id)

    async def _skip(
        self,
        file: DownloadedFile,
        show: Show,
        reason: str,
        *,
        dry_run: bool,
        sink: EventSink,
        detail: str | None = None,
    ) -> RouteOutcome:
        """Refuse to route a file.

        Args:
            file: The file that cannot be routed.
            show: Its show.
            reason: Why, stored as the file's error message.
            dry_run: When True nothing is written or committed.
            sink: Event sink for the skip warning.
            detail: Wording for the warning event; defaults to *reason* with the show.

        Returns:
            ``FAILED`` after committing ``ERROR`` in a real run, otherwise
            ``SKIPPED_NO_COMMIT``.
        """
        logger.warning("Cannot route file id=%d (show id=%d): %s", file.id, show.id, reason)
        await sink(
            "warn",
            f"Skipped {file.original_filename!r}: " + (detail or f"show {show.title!r}: {reason}"),
            {"file_id": file.id, "show_id": show.id},
        )
        if dry_run:
            return RouteOutcome.SKIPPED_NO_COMMIT
        file.status = FileStatus.ERROR
        file.error_message = reason
        await self.session.flush()
        await self.session.commit()
        return RouteOutcome.FAILED

    async def _complete_prior_move(
        self,
        file: DownloadedFile,
        show: Show,
        source: Path,
        dest: Path,
        sink: EventSink,
    ) -> bool:
        """Finish a ROUTING retry whose move completed but whose commit did not.

        If the source is already gone but the dest exists, record ROUTED and
        commit; the caller must then skip its own closing flush/commit.

        Args:
            file: The file being routed.
            show: Its show.
            source: Decoded staging path.
            dest: Computed destination.
            sink: Event sink.

        Returns:
            True when the retry was completed (and committed) here, False when
            this is not a retry and normal routing should continue.

        Raises:
            FileNotFoundError: The destination exists but its size does not match
                the tracked file, so it is not assumed to be our own prior move.
        """
        if source.exists() or not dest.exists() or str(file.local_path) == str(dest):
            return False
        # Verify dest actually holds *this* file's content before
        # accepting "my own prior move must have succeeded" —
        # otherwise a genuine destination collision landing
        # exactly when a retry is in flight would misattribute
        # someone else's file to this DB row. file_size == 0 means
        # "unknown" (e.g. legacy rows predating this field) and
        # skips the check, matching the prior, unverified behavior.
        if file.file_size and dest.stat().st_size != file.file_size:
            raise FileNotFoundError(
                f"Staging file not found: {source} (destination {dest} "
                "exists but its size does not match the tracked file, "
                "so this is not assumed to be our own prior move)"
            )
        logger.warning(
            "Retry: staging gone but dest exists for file id=%d; marking ROUTED",
            file.id,
        )
        await sink(
            "info",
            f"Already routed (retry): {file.original_filename!r} → {dest}",
            {"file_id": file.id, "dest": str(dest)},
        )
        await self._mark_routed(file, dest, show.id)
        await self.session.flush()
        await self.session.commit()
        return True

    async def _move_to_destination(
        self, file: DownloadedFile, show: Show, source: Path, dest: Path, sink: EventSink
    ) -> None:
        """Move *source* to *dest*, tolerating a copy that cannot delete the original.

        Args:
            file: The file being routed.
            show: Its show (for event context).
            source: Decoded staging path.
            dest: Final destination path.
            sink: Event sink.

        Raises:
            OSError: The move failed and *dest* does not hold a full copy of *source*.
        """
        move_exc = move_file(source, dest)
        if move_exc is not None:
            logger.warning(
                "Routed %s → %s, but could not remove the original "
                "(likely no delete permission on the source share): %s",
                source,
                dest,
                move_exc,
            )
            await sink(
                "warn",
                f"Routed {file.original_filename!r} → {dest}, but could not "
                f"delete the original at {source} ({move_exc}). "
                f"Remove it manually to reclaim space.",
                {
                    "file_id": file.id,
                    "show": show.title,
                    "dest": str(dest),
                    "leftover_source": str(source),
                },
            )
        else:
            logger.info("Routed %s → %s", source, dest)
            await sink(
                "info",
                f"Routed {file.original_filename!r} → {dest}",
                {"file_id": file.id, "show": show.title, "dest": str(dest)},
            )

    async def _place_file(
        self, file: DownloadedFile, show: Show, source: Path, dest: Path, sink: EventSink
    ) -> None:
        """Put *source* at *dest* (or a collision-free sibling) and mark it routed.

        Args:
            file: The file being routed.
            show: Its show.
            source: Decoded staging path.
            dest: Computed destination.
            sink: Event sink.

        Raises:
            FileNotFoundError: The staging file does not exist.
            OSError: The move failed unrecoverably.
        """
        if not source.exists():
            raise FileNotFoundError(f"Staging file not found: {source}")

        # Resolve basename collision: if dest is already occupied by a
        # *different* file, add a numeric suffix rather than overwriting.
        unique = unique_destination(dest, file.local_path)
        if unique != dest:
            dest = unique
            logger.warning(
                "Destination collision for file id=%d; writing to %s instead",
                file.id,
                dest,
            )

        # Synthetic import files already live at their final path —
        # skip the move to avoid shutil.Error(src == dst).
        if str(source) == str(dest):
            logger.info(
                "File id=%d already at destination; no move needed: %s",
                file.id,
                dest,
            )
            await sink(
                "info",
                f"Already at destination: {file.original_filename!r}",
                {"file_id": file.id, "dest": str(dest)},
            )
            await self._mark_routed(file, None, show.id)
            return

        await self._move_to_destination(file, show, source, dest, sink)
        # Only point local_path at dest once the move (or the NAS
        # copy-then-failed-delete fallback) has actually happened.
        # Writing this before the move and then crashing before
        # shutil.move runs would durably orphan the file: the DB
        # would say it's at dest while the file is still sitting
        # untouched at the old staging path, with no durable record
        # of where it really is. A crash *after* the move but before
        # the commit is still recovered by the ROUTING-retry branch
        # (_complete_prior_move) on the next run.
        await self._mark_routed(file, dest, show.id)

    def _boundary_violation(self, source: str | None, dest: Path) -> str | None:
        """Explain why moving *source* to *dest* is not permitted, if it isn't.

        Args:
            source: The file's stored ``local_path``, possibly still encoded.
            dest: The computed destination.

        Returns:
            The reason, or None when both ends are permitted.
        """
        if source is not None and not self.boundary.in_media(decode_path_bytes(source)):
            return "Source file is outside the configured media folders"
        if not self.boundary.in_library(str(dest)):
            return "Destination is outside the configured library folders"
        return None

    @staticmethod
    def _destination(
        file: DownloadedFile, show: Show, episode: Episode | None, *, is_movie: bool
    ) -> Path:
        """Compute where *file* belongs, taking a missing season from its episode.

        Args:
            file: The file being routed.
            show: Its show; ``local_path`` must be set.
            episode: The file's episode, if one was found.
            is_movie: Whether the show is a movie (movies never use a season).

        Returns:
            The destination path.
        """
        season = file.parsed_season
        if season is None and episode is not None:
            season = episode.season_number
        return final_path_for(
            str(show.local_path), season, file.original_filename, is_movie=is_movie
        )

    async def _route_one(
        self, file: DownloadedFile, show: Show, *, dry_run: bool, sink: EventSink
    ) -> RouteOutcome:
        """Route a single file, owning its per-file flush/commit.

        Args:
            file: The MATCHED/ROUTING file.
            show: Its show.
            dry_run: Plan and log only; no status change, move or commit.
            sink: Event sink.

        Returns:
            How the file ended; a dry-run plan counts as ``ROUTED``.
        """
        if show.local_path is None:
            return await self._skip(
                file,
                show,
                "Show has no local_path configured",
                dry_run=dry_run,
                sink=sink,
                detail=f"show {show.title!r} has no local path configured",
            )
        if not self.boundary.in_library(show.local_path):
            return await self._skip(
                file,
                show,
                "Show's local path is outside the configured library folders",
                dry_run=dry_run,
                sink=sink,
            )

        # The episode is settled before anything moves.
        is_movie = (show.content_type or show.media_type) == "movie"
        episode = None if is_movie else await self._find_episode(file, show.id)
        dest = self._destination(file, show, episode, is_movie=is_movie)

        # A link below the show folder, or a stored source path, can still lead
        # outside, so both ends of the move are checked.
        violation = self._boundary_violation(file.local_path, dest)
        if violation:
            return await self._skip(file, show, violation, dry_run=dry_run, sink=sink)

        if not is_movie and episode is None and not self._already_moved(file):
            return await self._hold(file, show, dry_run=dry_run, sink=sink)

        if dry_run:
            logger.info(
                "[DRY RUN] Would route %s → %s",
                file.local_path or file.original_filename,
                dest,
            )
            await sink(
                "info",
                f"[Dry run] Would route {file.original_filename!r} → {dest}",
                {"file_id": file.id, "dest": str(dest)},
            )
            return RouteOutcome.ROUTED

        file.status = FileStatus.ROUTING
        await self.session.flush()
        await self.session.commit()

        staging_path: str | None = file.local_path
        outcome = RouteOutcome.ROUTED
        try:
            if file.local_path is None:
                raise FileNotFoundError(f"File id={file.id} has no local_path in staging")

            # local_path may be percent-encoded (see path_transport) if it
            # was ever written by a code path that stores the JSON/DB-safe
            # encoded form — decode back to the real bytes before touching
            # the filesystem. A no-op for the plain paths this orchestrator
            # normally sees.
            source = Path(decode_path_bytes(file.local_path))

            # A completed retry has already committed; skip the closing commit.
            if await self._complete_prior_move(file, show, source, dest, sink):
                return RouteOutcome.ROUTED
            await self._place_file(file, show, source, dest, sink)
        except Exception as exc:
            logger.error(
                "Failed to route file id=%d (%s): %s",
                file.id,
                file.original_filename,
                exc,
            )
            await sink(
                "error",
                f"Failed to route {file.original_filename!r}: {exc}",
                {"file_id": file.id, "error": str(exc)},
            )
            # Status is ROUTED only if a later step failed after _mark_routed();
            # that file has always been counted as both routed and failed.
            was_routed = file.status == FileStatus.ROUTED
            # Reset local_path to the original staging path so a future retry
            # can still locate the source file.
            file.local_path = staging_path
            file.status = FileStatus.ERROR
            file.error_message = str(exc)
            outcome = RouteOutcome.ROUTED_THEN_FAILED if was_routed else RouteOutcome.FAILED

        await self.session.flush()
        await self.session.commit()
        return outcome

    async def run(
        self,
        dry_run: bool = False,
        on_progress: OnProgress | None = None,
        on_event: OnEvent | None = None,
    ) -> RouteResult:
        """Route all MATCHED files to their final locations.

        Transitions: MATCHED → ROUTING → ROUTED (or ERROR on failure).
        The staging file is moved (not copied) so disk space is reclaimed. If
        the destination filesystem allows writes but not deletes (e.g. a
        deliberately delete-restricted NAS account), a copy that succeeds but
        fails to remove the original is still treated as ROUTED, with a
        warning logged instead of an error — see ``_move_to_destination()``.

        Args:
            dry_run: Log what would happen without moving any files.
            on_progress: Optional async callback(current, total, message).
            on_event: Optional async callback(level, message, ctx) for
                structured per-file event log entries.

        Returns:
            RouteResult with counts.
        """

        sink = EventSink(on_event, swallow_errors=True)

        stmt = (
            select(DownloadedFile, Show)
            .join(Show, DownloadedFile.show_id == Show.id)
            .where(DownloadedFile.status.in_([FileStatus.MATCHED, FileStatus.ROUTING]))
        )
        rows = list((await self.session.execute(stmt)).all())
        total = len(rows)

        counts: Counter[RouteOutcome] = Counter()
        for idx, (file, show) in enumerate(rows, 1):
            if on_progress:
                await on_progress(idx, total, f"Routing {file.original_filename}")
            counts[await self._route_one(file, show, dry_run=dry_run, sink=sink)] += 1

        files_routed = counts[RouteOutcome.ROUTED] + counts[RouteOutcome.ROUTED_THEN_FAILED]
        files_failed = counts[RouteOutcome.FAILED] + counts[RouteOutcome.ROUTED_THEN_FAILED]
        if dry_run:
            logger.info(
                "Route dry-run complete: %d would be routed (dry_run=True)",
                files_routed,
            )
        else:
            logger.info("Route complete: %d routed, %d failed", files_routed, files_failed)

        return RouteResult(
            files_routed=files_routed,
            files_failed=files_failed,
            dry_run=dry_run,
        )
