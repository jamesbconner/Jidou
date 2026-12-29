"""Scan Local Files and link-file against a real PostgreSQL and real files.

Skipped unless ``JIDOU_TEST_PG_URL`` names an asyncpg URL of a throwaway
database already migrated to ``alembic upgrade head``. Every test runs inside
one outer transaction that is rolled back afterwards.
"""

import os
from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from jidou.api.routes.show_episodes import link_episode_file
from jidou.api.routes.show_local_files import scan_show_local_files
from jidou.models.downloaded_file import DownloadedFile, FileStatus, MatchedBy
from jidou.models.episode import Episode
from jidou.models.show import Show
from jidou.orchestrators.episode_link_orchestrator import EpisodeLinkOrchestrator
from jidou.schemas.show_schema import LinkFileRequest, ScannedFileMatch
from jidou.services.media_boundary import MediaBoundary
from jidou.services.path_transport import encode_path_bytes
from jidou.services.synthetic_file import synthetic_remote_path

_PG_URL = os.environ.get("JIDOU_TEST_PG_URL")

pytestmark = [
    pytest.mark.skipif(
        not _PG_URL,
        reason="JIDOU_TEST_PG_URL is not set (needs a throwaway PostgreSQL migrated to head)",
    ),
    pytest.mark.usefixtures("any_media_folder"),
]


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


async def _show(db: AsyncSession, root: Path) -> tuple[Show, Episode, Episode]:
    """Insert ``Example Show`` rooted at *root* with S02E01 and S02E02."""
    show = Show(tmdb_id=990002, title="Example Show", media_type="tv", local_path=str(root))
    db.add(show)
    await db.flush()
    episodes = [
        Episode(show_id=show.id, tmdb_id=990200 + n, season_number=2, episode_number=n, name="e")
        for n in (1, 2)
    ]
    db.add_all(episodes)
    await db.flush()
    return show, episodes[0], episodes[1]


def _media(root: Path, relative: str) -> str:
    """Create a small media file under *root* and return its path."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"video")
    return str(path)


async def _row(db: AsyncSession, show: Show, path: str, **kw: object) -> DownloadedFile:
    """Insert a file row for *path*; unlinked and UNMATCHED unless told otherwise."""
    values: dict[str, object] = {
        "show_id": show.id,
        "original_filename": Path(path).name,
        "remote_path": f"/remote/{Path(path).name}",
        "local_path": encode_path_bytes(path),
        "status": FileStatus.UNMATCHED,
        "file_size": 0,
    }
    values.update(kw)
    row = DownloadedFile(**values)
    db.add(row)
    await db.flush()
    return row


def _no_new_episodes() -> MagicMock:
    """A TMDB service whose episode refresh fails, which the scan treats as nothing new."""
    return MagicMock()


async def _scan(db: AsyncSession, show: Show) -> list[ScannedFileMatch]:
    return await scan_show_local_files(show.id, db_session=db, llm=None, tmdb=_no_new_episodes())


async def _rows(db: AsyncSession, show: Show) -> list[DownloadedFile]:
    stmt = select(DownloadedFile).where(DownloadedFile.show_id == show.id)
    return list((await db.execute(stmt)).scalars().all())


async def _link(db: AsyncSession, show: Show, ep: Episode, path: str, **kw: bool) -> object:
    payload = LinkFileRequest(path=encode_path_bytes(path), **kw)
    return await link_episode_file(show.id, ep.id, payload, db_session=db)


@pytest.mark.parametrize(
    "status", [FileStatus.UNMATCHED, FileStatus.ROUTED, FileStatus.MATCHED, FileStatus.ERROR]
)
async def test_scan_offers_a_known_file_with_no_episode(
    session: AsyncSession, tmp_path: Path, status: FileStatus
) -> None:
    show, _, _ = await _show(session, tmp_path)
    row = await _row(session, show, _media(tmp_path, "Season 02/Show S02E01.mkv"), status=status)

    results = await _scan(session, show)

    assert [(r.file_id, r.status) for r in results] == [(row.id, "matched")]


@pytest.mark.parametrize("status", [FileStatus.IGNORED, FileStatus.ROUTING])
async def test_scan_hides_ignored_and_in_flight_files(
    session: AsyncSession, tmp_path: Path, status: FileStatus
) -> None:
    show, _, _ = await _show(session, tmp_path)
    await _row(session, show, _media(tmp_path, "Season 02/Show S02E01.mkv"), status=status)

    assert await _scan(session, show) == []


async def test_scan_hides_a_linked_file(session: AsyncSession, tmp_path: Path) -> None:
    show, ep, _ = await _show(session, tmp_path)
    path = _media(tmp_path, "Season 02/Show S02E01.mkv")
    await _row(session, show, path, episode_id=ep.id, status=FileStatus.ROUTED)

    assert await _scan(session, show) == []


async def test_scan_recognises_a_name_with_a_percent_sign(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, ep, _ = await _show(session, tmp_path)
    path = _media(tmp_path, "Season 02/100% Show S02E01.mkv")
    await _row(session, show, path, episode_id=ep.id, status=FileStatus.ROUTED)

    assert await _scan(session, show) == []


async def test_scan_reports_conflict_for_an_episode_another_row_links(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, ep, _ = await _show(session, tmp_path)
    await _row(
        session,
        show,
        str(tmp_path / "Season 02/other.mkv"),
        episode_id=ep.id,
        status=FileStatus.MATCHED,
    )
    _media(tmp_path, "Season 02/other.mkv")
    _media(tmp_path, "Season 02/Show S02E01.mkv")

    assert [r.status for r in await _scan(session, show)] == ["conflict"]


async def test_link_reuses_the_existing_row(session: AsyncSession, tmp_path: Path) -> None:
    show, ep, _ = await _show(session, tmp_path)
    path = _media(tmp_path, "Season 02/Show S02E01.mkv")
    row = await _row(session, show, path, error_message="no episode")

    await _link(session, show, ep, path)

    assert [r.id for r in await _rows(session, show)] == [row.id]
    assert (row.episode_id, row.status) == (ep.id, FileStatus.ROUTED)
    assert (row.matched_by, row.error_message) == (MatchedBy.MANUAL, None)
    assert (row.parsed_season, row.parsed_episode) == (2, 1)
    assert (ep.file_tracked, ep.tracked_source) == (True, "match")


async def test_link_moves_the_file_into_the_season_folder(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, ep, _ = await _show(session, tmp_path)
    source = _media(tmp_path, "loose/Show S02E01.mkv")

    await _link(session, show, ep, source)

    dest = tmp_path / "Season 02" / "Show S02E01.mkv"
    assert dest.read_bytes() == b"video"
    assert not Path(source).exists()
    (row,) = await _rows(session, show)
    assert row.local_path == encode_path_bytes(str(dest))
    assert row.remote_path == synthetic_remote_path(encode_path_bytes(str(dest)))
    assert ep.tracked_filename == encode_path_bytes(str(dest))


async def test_link_does_not_move_a_file_from_outside_the_show_folder(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, ep, _ = await _show(session, tmp_path / "show")
    outside = _media(tmp_path, "elsewhere/Show S02E01.mkv")
    linker = EpisodeLinkOrchestrator(session, MediaBoundary((str(tmp_path),), ""))

    await linker.link(show, ep, encode_path_bytes(outside))

    assert Path(outside).exists()
    assert not (tmp_path / "show" / "Season 02").exists()


async def test_link_does_not_move_a_file_behind_a_folder_link_that_leaves_the_show(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, ep, _ = await _show(session, tmp_path / "show")
    outside = _media(tmp_path, "elsewhere/Show S02E01.mkv")
    (tmp_path / "show").mkdir()
    try:
        (tmp_path / "show" / "out").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    except OSError:
        pytest.skip("this platform does not allow creating symlinks")
    linker = EpisodeLinkOrchestrator(session, MediaBoundary((str(tmp_path),), ""))

    await linker.link(
        show, ep, encode_path_bytes(str(tmp_path / "show" / "out" / Path(outside).name))
    )

    assert Path(outside).exists()
    assert not (tmp_path / "show" / "Season 02").exists()


async def test_link_refuses_a_path_with_parent_segments(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, ep, _ = await _show(session, tmp_path)
    source = _media(tmp_path, "loose/Show S02E01.mkv")

    with pytest.raises(HTTPException) as err:
        await _link(session, show, ep, str(tmp_path / "loose" / ".." / "loose" / Path(source).name))

    assert err.value.status_code == 422
    assert Path(source).exists()


async def test_link_never_overwrites_a_file_at_the_destination(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, ep, _ = await _show(session, tmp_path)
    occupant = tmp_path / "Season 02" / "Show S02E01.mkv"
    occupant.parent.mkdir()
    occupant.write_bytes(b"original")
    source = _media(tmp_path, "loose/Show S02E01.mkv")

    await _link(session, show, ep, source)

    assert occupant.read_bytes() == b"original"
    assert (tmp_path / "Season 02" / "Show S02E01.1.mkv").read_bytes() == b"video"


async def test_link_keeps_going_when_the_original_cannot_be_deleted(
    session: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    show, ep, _ = await _show(session, tmp_path)
    source = _media(tmp_path, "loose/Show S02E01.mkv")

    def _copy_then_fail(src: str, dst: str) -> None:
        Path(dst).write_bytes(Path(src).read_bytes())
        raise PermissionError("no delete permission")

    monkeypatch.setattr("jidou.services.file_move.shutil.move", _copy_then_fail)

    await _link(session, show, ep, source)

    assert ep.file_tracked is True
    assert Path(source).exists()
    assert "could not remove the original" in caplog.text


async def test_link_changes_nothing_when_the_move_fails(
    session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    show, ep, _ = await _show(session, tmp_path)
    source = _media(tmp_path, "loose/Show S02E01.mkv")

    def _fail(src: str, dst: str) -> None:
        raise PermissionError("read-only share")

    monkeypatch.setattr("jidou.services.file_move.shutil.move", _fail)

    with pytest.raises(HTTPException) as err:
        await _link(session, show, ep, source)

    assert err.value.status_code == 422
    assert Path(source).exists()
    assert await _rows(session, show) == []


async def test_link_leaves_a_file_shared_with_another_episode_in_place(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, first, second = await _show(session, tmp_path)
    path = _media(tmp_path, "loose/Show S02E01E02.mkv")
    await _row(session, show, path, episode_id=first.id, status=FileStatus.ROUTED)

    await _link(session, show, second, path)

    assert Path(path).exists()
    assert second.file_tracked is True


async def test_link_double_episode_ignores_a_leftover_placeholder(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, first, second = await _show(session, tmp_path)
    path = _media(tmp_path, "Season 02/Show S02E01E02.mkv")
    await _row(session, show, path, episode_id=first.id, status=FileStatus.ROUTED)
    await _row(
        session,
        show,
        path,
        remote_path=synthetic_remote_path(encode_path_bytes(path)),
        status=FileStatus.ROUTED,
    )

    await _link(session, show, second, path)

    assert sorted(r.episode_id or 0 for r in await _rows(session, show)) == [first.id, second.id]


async def test_link_refuses_a_file_owned_by_another_show(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, ep, _ = await _show(session, tmp_path)
    other = Show(tmdb_id=990003, title="Other Show", media_type="tv")
    session.add(other)
    await session.flush()
    path = _media(tmp_path, "loose/Show S02E01.mkv")
    await _row(session, other, path)

    with pytest.raises(HTTPException) as err:
        await _link(session, show, ep, path)

    assert err.value.status_code == 422
    assert Path(path).exists()


async def test_link_replaces_an_unlinked_synthetic_row(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, ep, _ = await _show(session, tmp_path)
    path = _media(tmp_path, "Season 02/Show S02E01.mkv")
    await _row(
        session,
        show,
        path,
        remote_path=synthetic_remote_path(encode_path_bytes(path)),
        status=FileStatus.ROUTED,
    )

    await _link(session, show, ep, path)

    (row,) = await _rows(session, show)
    assert row.episode_id == ep.id


@pytest.mark.parametrize("specials_on", [False, True])
async def test_scan_of_a_specials_folder_never_proposes_a_regular_episode(
    session: AsyncSession, tmp_path: Path, specials_on: bool
) -> None:
    show, _, _ = await _show(session, tmp_path)
    show.sync_specials = specials_on
    # Season 2 holds an episode 1, which must not stand in for special 1.
    _media(tmp_path, "Specials/Example Show - 01.mkv")

    (result,) = await scan_show_local_files(show.id, db_session=session, llm=None)

    assert (result.status, result.season, result.episode) == ("unmatched", 0, None)
    assert (result.note is None) is specials_on
