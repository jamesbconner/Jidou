"""API routes for downloaded file management."""

import asyncio
import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import ColumnElement, false, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from jidou.api.dependencies import get_llm_service, get_tmdb
from jidou.api.file_read_query import reload_file_read, select_file_read
from jidou.api.lookups import get_or_404, one_or_404
from jidou.api.query_params import parse_enum_query
from jidou.config import settings
from jidou.database import get_session
from jidou.models.downloaded_file import DownloadedFile, FileStatus, IgnoredReason
from jidou.orchestrators.manual_match_orchestrator import ManualMatchOrchestrator
from jidou.schemas.file_schema import (
    FileMatchRequest,
    FilePatch,
    FileRead,
    VerifyPathsRequest,
    VerifyPathsResponse,
)
from jidou.services.alias_handling import sanitize_alias
from jidou.services.file_relink import (
    EpisodeAlreadyTrackedError,
    EpisodeShowMismatchError,
    reassign_show,
    relink_episode,
)
from jidou.services.folder_routing import ids_in_folder, is_below_scan_root
from jidou.services.llm_service import LLMService
from jidou.services.media_boundary import MediaBoundary
from jidou.services.path_transport import decode_path_bytes
from jidou.services.show_search import escape_like
from jidou.services.tmdb import TMDBService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/files", tags=["files"])


async def _folder_filter(
    db_session: AsyncSession, filters: list[Any], folder_path: str
) -> ColumnElement[bool]:
    """Build the filter for files whose folder has path *folder_path*.

    The database narrows by path prefix (a cheap superset); the exact folder rule
    is then applied in Python so it is the one the parse stage uses.

    Args:
        db_session: DB session.
        filters: Filters already built for the listing.
        folder_path: Requested folder path.

    Returns:
        A predicate on the file id (false when no file is in that folder).

    Raises:
        HTTPException: 422 if *folder_path* is blank or not strictly below a scan
            root (which also keeps a request from scanning every file).
    """
    prefix = folder_path.strip().rstrip("/")
    if not prefix:
        raise HTTPException(status_code=422, detail="folder_path must not be blank")
    roots = settings.folder_scan_roots
    if not is_below_scan_root(prefix, roots):
        raise HTTPException(status_code=422, detail="folder_path must be inside a scan root")
    stmt = select(DownloadedFile.id, DownloadedFile.remote_path).where(
        *filters, DownloadedFile.remote_path.like(f"{escape_like(prefix)}/%", escape="\\")
    )
    rows = (await db_session.execute(stmt)).all()
    ids = ids_in_folder([(row[0], row[1]) for row in rows], prefix, roots)
    return DownloadedFile.id.in_(ids) if ids else false()


@router.get("", response_model=list[FileRead])
async def list_files(
    response: Response,
    status: str | None = None,
    show_id: int | None = None,
    search: str | None = None,
    show_ignored: bool = False,
    duplicates_only: bool = False,
    parsed_show_name: str | None = None,
    no_parsed_name: bool = False,
    folder_path: str | None = None,
    limit: int = Query(default=50, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db_session: AsyncSession = Depends(get_session),  # noqa: B008
) -> list[DownloadedFile]:
    """List tracked downloaded files with optional filters.

    Args:
        status: Filter by file status (``discovered``, ``downloaded``, etc.).
        show_id: Filter by matched show ID.
        search: Case-insensitive substring match on ``original_filename``.
        show_ignored: When *status* is unset, include ``ignored`` files in the
            unfiltered result. Has no effect when *status* is explicitly
            provided — an explicit filter always wins.
        duplicates_only: Only return files flagged as duplicates of an
            earlier file for the same episode (``duplicate_of_file_id`` set).
        parsed_show_name: Only return files whose parsed show name equals this
            value, ignoring case and surrounding whitespace (the same
            normalization used when a manual match stores the name as an
            alias).
        no_parsed_name: Only return files with no parsed show name (null or blank).
        folder_path: Only return files whose folder (see
            :func:`~jidou.services.folder_routing.folder_candidate`) has exactly this
            full path, so season folders group with their show.
        limit: Maximum results to return (1-1000, default 50).
        offset: Number of results to skip for pagination.
        response: FastAPI response object used to set ``X-Total-Count`` header.
        db_session: DB session (injected).

    Returns:
        List of files ordered by creation time descending.

    Raises:
        HTTPException: 400 if *status* is not a valid :class:`FileStatus`.
        HTTPException: 422 if *parsed_show_name* is provided but blank, or *folder_path* is
            blank or not inside a scan root.
    """
    filters = []

    file_status = parse_enum_query(status, FileStatus, "status")
    if file_status is not None:
        filters.append(DownloadedFile.status == file_status)
    elif not show_ignored:
        filters.append(DownloadedFile.status != FileStatus.IGNORED)

    if show_id is not None:
        filters.append(DownloadedFile.show_id == show_id)

    if search is not None:
        filters.append(DownloadedFile.original_filename.ilike(f"%{search}%"))

    if duplicates_only:
        filters.append(DownloadedFile.duplicate_of_file_id.is_not(None))

    if parsed_show_name is not None:
        wanted = sanitize_alias(parsed_show_name)
        if not wanted:
            raise HTTPException(status_code=422, detail="parsed_show_name must not be blank")
        filters.append(func.lower(func.trim(DownloadedFile.parsed_show_name)) == wanted)

    if no_parsed_name:
        filters.append(func.trim(func.coalesce(DownloadedFile.parsed_show_name, "")) == "")

    if folder_path is not None:
        filters.append(await _folder_filter(db_session, filters, folder_path))

    total = await db_session.scalar(
        select(func.count()).select_from(DownloadedFile).where(*filters)
    )
    response.headers["X-Total-Count"] = str(total or 0)

    stmt = (
        select_file_read()
        .where(*filters)
        .order_by(DownloadedFile.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    result = await db_session.execute(stmt)
    return list(result.scalars().all())


@router.post("/verify-paths", response_model=VerifyPathsResponse)
async def verify_paths(payload: VerifyPathsRequest) -> VerifyPathsResponse:
    """Check which of the given candidate paths currently exist on disk.

    Pure filesystem check, no database access — used by pickers (e.g. the
    "Pick existing file" match dropdown) to filter out stale candidates
    whose backing file was renamed/moved/deleted outside the app, without
    waiting for a Scan Local Files reconciliation pass to catch up.

    Only meaningful for paths known to be container-side (e.g. a real
    ``DownloadedFile.local_path`` from the normal download/route pipeline).
    Callers must not send paths that might be host/catalog references
    outside this container's filesystem (import-tracked files) — those can
    never resolve here regardless of whether the file is still present, so
    they would always be reported as missing.

    Args:
        payload: Candidate paths to check (max 500 per request), in the
            JSON/DB-safe encoded transport form (see ``path_transport.py``).

    Returns:
        The subset of ``payload.paths`` that are real files right now, in
        their original (still-encoded) form.
    """
    # Filesystem I/O is synchronous — run it off the event loop, same as the
    # local-directory walk in the scan-local-files endpoint. Paths are stored
    # encoded (literal '%' as '%25', non-UTF-8 bytes escaped) so must be
    # decoded before touching disk, same as link-file/RouteOrchestrator.
    # Paths outside the media folders are reported absent without being touched,
    # so this can't be used to probe the rest of the host.
    boundary = MediaBoundary.from_settings(settings)

    def _exists(path: str) -> bool:
        return boundary.in_media(path) and Path(path).is_file()

    exists = await asyncio.to_thread(lambda: [_exists(decode_path_bytes(p)) for p in payload.paths])
    return VerifyPathsResponse(
        existing=[p for p, ok in zip(payload.paths, exists, strict=True) if ok]
    )


@router.get("/unmatched", response_model=list[FileRead])
async def list_unmatched_files(
    limit: int = 50,
    offset: int = 0,
    db_session: AsyncSession = Depends(get_session),  # noqa: B008
) -> list[DownloadedFile]:
    """List files that could not be automatically matched to a show.

    Returns files in ``unmatched`` status ordered by creation time descending.
    These files require manual review via ``POST /files/{id}/match``.

    Args:
        limit: Maximum results to return (default 50).
        offset: Number of results to skip for pagination.
        db_session: DB session (injected).

    Returns:
        List of unmatched :class:`DownloadedFile` records.
    """
    stmt = (
        select_file_read()
        .where(DownloadedFile.status == FileStatus.UNMATCHED)
        .order_by(DownloadedFile.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    result = await db_session.execute(stmt)
    return list(result.scalars().all())


@router.get("/{file_id}", response_model=FileRead)
async def get_file(
    file_id: int,
    db_session: AsyncSession = Depends(get_session),  # noqa: B008
) -> DownloadedFile:
    """Get a single downloaded-file record.

    Args:
        file_id: Database primary key.
        db_session: DB session (injected).

    Returns:
        The matching :class:`DownloadedFile` record.

    Raises:
        HTTPException: 404 if the file is not found.
    """
    stmt = select_file_read().where(DownloadedFile.id == file_id)
    file = await one_or_404(db_session, stmt, detail="File not found")
    return file


@router.get("/{file_id}/tmdb-suggestions")
async def tmdb_suggestions(
    file_id: int,
    db_session: AsyncSession = Depends(get_session),  # noqa: B008
) -> dict[str, Any]:
    """Return TMDB search results for an unmatched file based on its parsed show name.

    Uses the file's ``parsed_show_name`` (set by the parse pipeline) as the
    search query.  Results are cached by the TMDB service layer.

    Args:
        file_id: Database primary key of the unmatched file.
        db_session: DB session (injected).

    Returns:
        ``{"query": str, "results": [...]}`` with up to 6 TMDB candidates.

    Raises:
        HTTPException: 404 if the file is not found.
        HTTPException: 422 if the file has no parsed show name to search with.
    """
    file = await get_or_404(
        db_session, DownloadedFile, DownloadedFile.id == file_id, detail="File not found"
    )

    query = file.parsed_show_name or ""
    if not query:
        raise HTTPException(
            status_code=422,
            detail="File has no parsed_show_name; run the parse phase first",
        )

    tmdb = TMDBService()
    data = await tmdb.search(query, media_type="multi")
    tv_movie = [r for r in data.get("results", []) if r.get("media_type") in ("tv", "movie")]
    results = [
        {
            "tmdb_id": r.get("id"),
            "title": r.get("name") or r.get("title"),
            "media_type": r.get("media_type"),
            "overview": r.get("overview"),
            "poster_path": r.get("poster_path"),
            "first_air_date": r.get("first_air_date") or r.get("release_date"),
            "vote_average": r.get("vote_average"),
        }
        for r in tv_movie[:6]
    ]
    return {"query": query, "results": results}


_PG_UNIQUE_VIOLATION = "23505"
_PG_FOREIGN_KEY_VIOLATION = "23503"


async def _flush_patch(db_session: AsyncSession) -> None:
    """Flush a file PATCH, mapping constraint violations to client errors.

    Raises:
        HTTPException: 409 on a duplicate ``remote_path``; 422 on a dangling
            ``show_id``/``episode_id`` foreign key.
        IntegrityError: Any other integrity failure, re-raised after rollback.
    """
    try:
        await db_session.flush()
    except IntegrityError as exc:
        await db_session.rollback()
        pgcode = getattr(getattr(exc, "orig", None), "pgcode", None)
        if pgcode == _PG_UNIQUE_VIOLATION:
            raise HTTPException(
                status_code=409, detail="A file with that remote_path already exists"
            ) from None
        if pgcode == _PG_FOREIGN_KEY_VIOLATION:
            raise HTTPException(
                status_code=422, detail="Referenced show_id or episode_id does not exist"
            ) from None
        raise


@router.patch("/{file_id}", response_model=FileRead)
async def patch_file(
    file_id: int,
    payload: FilePatch,
    db_session: AsyncSession = Depends(get_session),  # noqa: B008
) -> DownloadedFile:
    """Manually override show_id, episode_id, status, or error_message on a file.

    Only fields explicitly provided in the request body are updated.
    Intended for operator correction of mismatched or stuck files.

    Args:
        file_id: Database primary key.
        payload: Fields to update.
        db_session: DB session (injected).

    Returns:
        The updated DownloadedFile record.

    Raises:
        HTTPException: 404 if the file is not found.
        HTTPException: 400 if the status value is not a valid FileStatus.
    """
    file = await get_or_404(
        db_session, DownloadedFile, DownloadedFile.id == file_id, detail="File not found"
    )

    fields = payload.model_fields_set
    try:
        if "show_id" in fields:
            await reassign_show(
                db_session,
                file,
                payload.show_id,
                keep_episode="episode_id" in fields,
                keep_error="error_message" in fields,
            )
        if "episode_id" in fields:
            await relink_episode(db_session, file, payload.episode_id)
    except EpisodeShowMismatchError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except EpisodeAlreadyTrackedError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    if "status" in fields and payload.status is not None:
        file.status = FileStatus(payload.status)
    if "error_message" in fields:
        file.error_message = payload.error_message
    await _flush_patch(db_session)
    refreshed = await reload_file_read(db_session, DownloadedFile.id == file_id)
    logger.info("Patched file id=%d fields=%s", file_id, payload.model_fields_set)
    return refreshed


@router.post("/{file_id}/ignore", response_model=FileRead)
async def ignore_file(
    file_id: int,
    db_session: AsyncSession = Depends(get_session),  # noqa: B008
) -> DownloadedFile:
    """Manually exclude a stray non-media file from matching forever.

    Escape hatch for files that will never be matched (documentaries,
    theatre recordings, etc.) but weren't caught by a configured noscan SFTP
    path — e.g. a one-off file mixed into an otherwise normal TV/movie
    folder. The row is kept (not deleted) so ``remote_path`` uniqueness
    still prevents the file from being re-downloaded.

    Args:
        file_id: Database primary key.
        db_session: DB session (injected).

    Returns:
        The updated :class:`DownloadedFile` record.

    Raises:
        HTTPException: 404 if the file is not found.
        HTTPException: 409 if the file is in a non-ignorable status.
    """
    file = await get_or_404(
        db_session, DownloadedFile, DownloadedFile.id == file_id, detail="File not found"
    )

    ignorable = {FileStatus.UNMATCHED, FileStatus.ERROR}
    if file.status not in ignorable:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot ignore a file with status '{file.status.value}'; "
            f"only {', '.join(s.value for s in ignorable)} files can be ignored",
        )

    file.status = FileStatus.IGNORED
    file.ignored_reason = IgnoredReason.MANUAL
    file.error_message = None

    await db_session.flush()
    refreshed = await reload_file_read(db_session, DownloadedFile.id == file_id)
    logger.info("Manually ignored file id=%d", file_id)
    return refreshed


@router.post("/{file_id}/match", response_model=FileRead)
async def manual_match_file(
    file_id: int,
    payload: FileMatchRequest,
    db_session: AsyncSession = Depends(get_session),  # noqa: B008
    tmdb: TMDBService = Depends(get_tmdb),  # noqa: B008
    llm: LLMService = Depends(get_llm_service),  # noqa: B008
) -> DownloadedFile:
    """Assign a show to an unmatched file, or reset it for automatic re-matching.

    Three modes controlled by the request body:

    * ``show_id`` supplied: assign an existing tracked show directly.
    * ``tmdb_id`` supplied: look up or create the show on demand from TMDB,
      then assign.  ``local_path`` is required when creating a new show.
    * Neither supplied: reset the file to ``downloaded`` for automatic
      re-processing by the parse pipeline.

    Args:
        file_id: Database primary key.
        payload: Match request; see :class:`FileMatchRequest` for fields.
        db_session: DB session (injected).

    Returns:
        The updated :class:`DownloadedFile` record.

    Raises:
        HTTPException: 404 if the file, show, or TMDB resource is not found.
        HTTPException: 409 if the file is in a non-re-matchable status (e.g. DOWNLOADING).
        HTTPException: 422 if the show has no ``local_path`` or if both
            ``show_id`` and ``tmdb_id`` are supplied.
    """
    if payload.show_id is not None and payload.tmdb_id is not None:
        raise HTTPException(
            status_code=422,
            detail="Provide either show_id or tmdb_id, not both",
        )

    file = await get_or_404(
        db_session, DownloadedFile, DownloadedFile.id == file_id, detail="File not found"
    )

    matchable = {
        FileStatus.DOWNLOADED,
        FileStatus.UNMATCHED,
        FileStatus.MATCHED,
        FileStatus.ROUTING,
        FileStatus.ROUTED,
        FileStatus.ERROR,
    }
    if file.status not in matchable:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot match a file with status '{file.status.value}'; "
            f"only {', '.join(s.value for s in matchable)} files can be matched",
        )

    matched = await ManualMatchOrchestrator(
        db_session, tmdb, llm, remote_roots=settings.folder_scan_roots
    ).match(file, payload)
    # The orchestrator commits; re-select so the response carries show/episode.
    return await reload_file_read(db_session, DownloadedFile.id == matched.id)
