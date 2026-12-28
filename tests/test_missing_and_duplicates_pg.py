"""Missing files are reported safely, replaceable, and duplicates and LLM matches are honest.

Skipped unless ``JIDOU_TEST_PG_URL`` names an asyncpg URL of a throwaway
database already migrated to ``alembic upgrade head``.
"""

import os
import threading
from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from jidou.api.routes.show_episodes import link_episode_file
from jidou.api.routes.show_local_files import scan_show_local_files
from jidou.models.downloaded_file import DownloadedFile, FileStatus, MatchedBy
from jidou.models.episode import Episode
from jidou.models.show import Show
from jidou.orchestrators.manual_match_orchestrator import ManualMatchOrchestrator
from jidou.orchestrators.route_orchestrator import RouteOrchestrator
from jidou.schemas.file_schema import FileMatchRequest
from jidou.schemas.show_schema import LinkFileRequest
from jidou.services.file_reconciliation import reconcile_local_file_existence
from jidou.services.file_relink import relink_episode
from jidou.services.media_boundary import MediaBoundary
from jidou.services.path_transport import encode_path_bytes

_PG_URL = os.environ.get("JIDOU_TEST_PG_URL")

pytestmark = [
    pytest.mark.skipif(
        not _PG_URL,
        reason="JIDOU_TEST_PG_URL is not set (needs a throwaway PostgreSQL migrated to head)",
    ),
    pytest.mark.usefixtures("any_media_folder"),
]

_NAME = "Example Show S02E03.mkv"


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


async def _show(db: AsyncSession, root: Path, *, media_type: str = "tv") -> Show:
    """Insert ``Example Show`` rooted at *root* with only S02E01."""
    show = Show(
        tmdb_id=990103, title="Example Show", media_type=media_type, local_path=str(root / "show")
    )
    db.add(show)
    await db.flush()
    await _episode(db, show, 1)
    return show


async def _episode(db: AsyncSession, show: Show, number: int) -> Episode:
    ep = Episode(
        show_id=show.id,
        tmdb_id=991300 + number,
        season_number=2,
        episode_number=number,
        name="e",
    )
    db.add(ep)
    await db.flush()
    return ep


async def _file(db: AsyncSession, root: Path, **values: object) -> DownloadedFile:
    """Insert a staged file, MATCHED with S02E03 unless *values* says otherwise."""
    source = root / "staging" / str(values.pop("name", _NAME))
    source.parent.mkdir(exist_ok=True)
    source.write_bytes(b"video")
    fields: dict[str, object] = {
        "original_filename": source.name,
        "remote_path": f"/remote/{source.name}",
        "local_path": str(source),
        "status": FileStatus.MATCHED,
        "matched_by": MatchedBy.HEURISTIC,
        "parsed_season": 2,
        "parsed_episode": 3,
        "file_size": 5,
    }
    fields.update(values)
    row = DownloadedFile(**fields)
    db.add(row)
    await db.flush()
    return row


def _router(db: AsyncSession, root: Path) -> RouteOrchestrator:
    return RouteOrchestrator(
        db, MediaBoundary(library_roots=(str(root),), staging_root=str(root / "staging"))
    )


def _library_file(root: Path, name: str = _NAME) -> Path:
    path = root / "show" / "Season 02" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"video")
    return path


async def test_reconcile_does_nothing_when_the_show_folder_is_unavailable(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path)
    gone = str(tmp_path / "show" / "Season 02" / _NAME)
    file = await _file(
        session, tmp_path, show_id=show.id, status=FileStatus.ROUTED, local_path=gone
    )

    result = await reconcile_local_file_existence(session, show.id)

    assert (result.marked_missing, file.status) == (0, FileStatus.ROUTED)


@pytest.mark.parametrize("inside", [True, False])
async def test_reconcile_checks_an_imported_record_only_inside_the_show_folder(
    session: AsyncSession, tmp_path: Path, inside: bool
) -> None:
    show = await _show(session, tmp_path)
    (tmp_path / "show").mkdir()
    path = str((tmp_path / "show" if inside else tmp_path / "elsewhere") / _NAME)
    file = await _file(
        session,
        tmp_path,
        show_id=show.id,
        status=FileStatus.ROUTED,
        local_path=path,
        remote_path=f"synthetic-import://{path}",
    )

    await reconcile_local_file_existence(session, show.id)

    assert file.status == (FileStatus.MISSING if inside else FileStatus.ROUTED)


async def test_a_library_file_that_reappears_is_routed_again(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path)
    ep = await _episode(session, show, 3)
    path = _library_file(tmp_path)
    file = await _file(
        session,
        tmp_path,
        show_id=show.id,
        episode_id=ep.id,
        status=FileStatus.MISSING,
        local_path=encode_path_bytes(str(path)),
    )

    await reconcile_local_file_existence(session, show.id)

    assert file.status == FileStatus.ROUTED


async def test_a_missing_file_does_not_block_its_replacement(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path)
    ep = await _episode(session, show, 3)
    new = _library_file(tmp_path, "Example Show S02E03 [new].mkv")
    old = await _file(
        session,
        tmp_path,
        show_id=show.id,
        episode_id=ep.id,
        status=FileStatus.ROUTED,
        local_path=str(tmp_path / "show" / "Season 02" / "gone.mkv"),
    )
    ep.file_tracked = True

    (result,) = await scan_show_local_files(show.id, db_session=session, llm=None)

    assert (result.status, result.replaces_missing) == ("matched", True)
    await link_episode_file(show.id, ep.id, LinkFileRequest(path=str(new)), db_session=session)
    await session.refresh(old)
    assert (old.episode_id, old.status) == (None, FileStatus.MISSING)
    assert ep.tracked_filename == str(new)


@pytest.mark.parametrize("how", ["manual_match", "relink"])
async def test_linking_by_hand_flags_a_duplicate(
    session: AsyncSession, tmp_path: Path, how: str
) -> None:
    show = await _show(session, tmp_path)
    ep = await _episode(session, show, 3)
    first = await _file(
        session, tmp_path, show_id=show.id, episode_id=ep.id, status=FileStatus.ROUTED
    )
    second = await _file(
        session,
        tmp_path,
        name="Example Show S02E03 v2.mkv",
        status=FileStatus.UNMATCHED,
        parsed_season=None,
        parsed_episode=None,
    )

    if how == "manual_match":
        await ManualMatchOrchestrator(session, MagicMock()).match(
            second, FileMatchRequest(show_id=show.id)
        )
    else:
        second.show_id = show.id
        ep.file_tracked = False
        await relink_episode(session, second, ep.id)

    assert second.duplicate_of_file_id == first.id


async def test_resaving_the_original_does_not_flag_it_as_its_own_copy(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path)
    ep = await _episode(session, show, 3)
    first = await _file(
        session, tmp_path, show_id=show.id, episode_id=ep.id, status=FileStatus.ROUTED
    )
    await _file(
        session,
        tmp_path,
        name="Example Show S02E03 v2.mkv",
        show_id=show.id,
        episode_id=ep.id,
        status=FileStatus.ROUTED,
        duplicate_of_file_id=first.id,
    )

    await ManualMatchOrchestrator(session, MagicMock()).match(
        first, FileMatchRequest(show_id=show.id)
    )

    assert first.duplicate_of_file_id is None


async def test_replacing_unlinks_a_missing_file_that_was_never_tracked(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path)
    ep = await _episode(session, show, 3)
    new = _library_file(tmp_path, "Example Show S02E03 [new].mkv")
    old = await _file(
        session,
        tmp_path,
        show_id=show.id,
        episode_id=ep.id,
        status=FileStatus.MISSING,
    )

    await link_episode_file(show.id, ep.id, LinkFileRequest(path=str(new)), db_session=session)

    await session.refresh(old)
    assert (old.episode_id, old.status) == (None, FileStatus.MISSING)


async def test_restoring_resolves_library_paths_off_the_event_loop(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path)
    path = _library_file(tmp_path)
    await _file(session, tmp_path, show_id=show.id, status=FileStatus.MISSING, local_path=str(path))
    on_loop: list[bool] = []

    def record(_self: MediaBoundary, _path: str) -> bool:
        on_loop.append(threading.current_thread() is threading.main_thread())
        return True

    with patch.object(MediaBoundary, "in_library", record):
        await reconcile_local_file_existence(session, show.id)

    assert on_loop and not any(on_loop)
