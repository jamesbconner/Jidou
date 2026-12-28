"""A file is moved only once its episode is known.

Skipped unless ``JIDOU_TEST_PG_URL`` names an asyncpg URL of a throwaway
database already migrated to ``alembic upgrade head``. Every test runs inside
one outer transaction that is rolled back afterwards.
"""

import os
from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from jidou.api.routes.orphans import resolve_orphan
from jidou.api.routes.show_episodes import clear_episode_file_tracking
from jidou.models.downloaded_file import DownloadedFile, FileStatus, MatchedBy
from jidou.models.episode import Episode
from jidou.models.orphan import OrphanedTrackingRecord
from jidou.models.show import Show
from jidou.orchestrators.manual_match_orchestrator import ManualMatchOrchestrator
from jidou.orchestrators.route_orchestrator import RouteOrchestrator
from jidou.orchestrators.show_rematch_orchestrator import ShowRematchOrchestrator
from jidou.orchestrators.sync_orchestrator import SyncOrchestrator
from jidou.orchestrators.tmdb_orchestrator import TMDBOrchestrator
from jidou.schemas.file_schema import FileMatchRequest
from jidou.schemas.orphan_schema import OrphanResolveRequest
from jidou.services.file_relink import relink_episode
from jidou.services.media_boundary import MediaBoundary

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


async def test_route_leaves_a_file_without_an_episode_where_it_is(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path)
    file = await _file(session, tmp_path, show_id=show.id)
    staged = Path(file.local_path or "")

    result = await _router(session, tmp_path).run()

    assert (result.files_routed, result.files_failed) == (0, 0)
    assert (file.status, file.local_path) == (FileStatus.UNMATCHED, str(staged))
    assert "S02E03" in (file.error_message or "")
    assert staged.exists()


async def test_route_moves_a_file_whose_episode_has_since_appeared(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path)
    ep = await _episode(session, show, 3)
    file = await _file(session, tmp_path, show_id=show.id)

    await _router(session, tmp_path).run()

    assert (file.status, file.episode_id) == (FileStatus.ROUTED, ep.id)
    assert Path(file.local_path or "") == tmp_path / "show" / "Season 02" / _NAME


async def test_route_dry_run_changes_nothing_for_a_file_without_an_episode(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path)
    file = await _file(session, tmp_path, show_id=show.id)

    await _router(session, tmp_path).run(dry_run=True)

    assert (file.status, file.error_message) == (FileStatus.MATCHED, None)


@pytest.mark.parametrize("appears", [True, False])
async def test_manual_match_refreshes_the_show_before_giving_up(
    session: AsyncSession, tmp_path: Path, appears: bool
) -> None:
    show = await _show(session, tmp_path)
    file = await _file(
        session, tmp_path, status=FileStatus.UNMATCHED, parsed_season=None, parsed_episode=None
    )

    async def refresh(_show: Show) -> bool:
        if appears:
            await _episode(session, show, 3)
        return appears

    refresher = MagicMock()
    refresher.refresh_episodes = AsyncMock(side_effect=refresh)
    await ManualMatchOrchestrator(session, MagicMock(), episode_refresher=refresher).match(
        file, FileMatchRequest(show_id=show.id)
    )

    refresher.refresh_episodes.assert_awaited_once()
    assert (file.show_id, file.matched_by) == (show.id, MatchedBy.MANUAL)
    assert file.status == (FileStatus.MATCHED if appears else FileStatus.UNMATCHED)
    assert (file.episode_id is not None) is appears
    assert (file.error_message is None) is appears


async def test_manual_match_of_a_movie_needs_no_episode(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path, media_type="movie")
    file = await _file(
        session, tmp_path, status=FileStatus.UNMATCHED, parsed_season=None, parsed_episode=None
    )
    refresher = MagicMock()
    refresher.refresh_episodes = AsyncMock()

    await ManualMatchOrchestrator(session, MagicMock(), episode_refresher=refresher).match(
        file, FileMatchRequest(show_id=show.id)
    )

    assert file.status == FileStatus.MATCHED
    refresher.refresh_episodes.assert_not_awaited()


async def test_gap_fill_revives_a_hand_matched_file_once_the_episode_exists(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path)
    file = await _file(
        session,
        tmp_path,
        show_id=show.id,
        status=FileStatus.UNMATCHED,
        matched_by=MatchedBy.MANUAL,
        error_message="not found",
    )
    tmdb = MagicMock()

    async def sync(_show: Show) -> None:
        await _episode(session, show, 3)

    tmdb.sync_show_episodes = AsyncMock(side_effect=sync)

    await SyncOrchestrator._fill_missing_episodes(MagicMock(session=session), tmdb)

    assert (file.status, file.error_message) == (FileStatus.MATCHED, None)
    assert file.episode_id is not None


async def test_gap_fill_leaves_an_unlinked_file_that_still_has_numbers(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path)
    await _episode(session, show, 3)
    file = await _file(
        session,
        tmp_path,
        show_id=show.id,
        status=FileStatus.UNMATCHED,
        matched_by=MatchedBy.MANUAL,
    )

    await SyncOrchestrator._fill_missing_episodes(MagicMock(session=session), AsyncMock())

    assert (file.status, file.episode_id) == (FileStatus.UNMATCHED, None)


@pytest.mark.parametrize(
    ("status", "after"),
    [(FileStatus.UNMATCHED, FileStatus.MATCHED), (FileStatus.ROUTED, FileStatus.ROUTED)],
)
async def test_picking_an_episode_sends_an_unmatched_file_on_to_routing(
    session: AsyncSession, tmp_path: Path, status: FileStatus, after: FileStatus
) -> None:
    show = await _show(session, tmp_path)
    ep = await _episode(session, show, 3)
    file = await _file(session, tmp_path, show_id=show.id, status=status, error_message="x")

    await relink_episode(session, file, ep.id)

    assert file.status == after


async def test_resolving_an_orphan_sends_an_unmatched_file_on_to_routing(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path)
    ep = await _episode(session, show, 3)
    file = await _file(
        session,
        tmp_path,
        show_id=show.id,
        status=FileStatus.UNMATCHED,
        parsed_season=None,
        parsed_episode=None,
    )
    orphan = OrphanedTrackingRecord(
        show_id=show.id,
        downloaded_file_id=file.id,
        tracked_source="match",
        old_season_number=1,
        old_episode_number=1,
    )
    session.add(orphan)
    await session.flush()

    await resolve_orphan(orphan.id, OrphanResolveRequest(episode_id=ep.id), db_session=session)

    assert (file.status, file.parsed_season, file.parsed_episode) == (FileStatus.MATCHED, 2, 3)


async def test_switching_episode_group_orphans_every_file_and_forgets_its_numbers(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path)
    ep = await _episode(session, show, 3)
    ep.file_tracked = True
    routed = await _file(
        session, tmp_path, show_id=show.id, episode_id=ep.id, status=FileStatus.ROUTED
    )
    pending = await _file(
        session, tmp_path, name="Example Show S02E03 v2.mkv", show_id=show.id, episode_id=ep.id
    )
    tmdb = MagicMock()
    tmdb.get_episode_group = AsyncMock(return_value={"name": "g", "groups": []})

    result = await TMDBOrchestrator(session, tmdb).apply_episode_group(show, "g")

    records = (
        await session.execute(
            select(OrphanedTrackingRecord).where(OrphanedTrackingRecord.show_id == show.id)
        )
    ).scalars()
    assert {r.downloaded_file_id for r in records} == {routed.id, pending.id}
    assert result.orphaned_file_count == 2
    await session.refresh(routed)
    await session.refresh(pending)
    assert (routed.status, routed.parsed_season, routed.parsed_episode) == (
        FileStatus.ROUTED,
        None,
        None,
    )
    assert (pending.status, pending.matched_by) == (FileStatus.UNMATCHED, MatchedBy.MANUAL)
    assert pending.parsed_episode is None


@pytest.mark.parametrize("unlink", ["episode_page", "patch"])
async def test_unlinking_drops_the_reason_so_it_does_not_look_held(
    session: AsyncSession, tmp_path: Path, unlink: str
) -> None:
    show = await _show(session, tmp_path)
    ep = await _episode(session, show, 3)
    status = FileStatus.ERROR if unlink == "episode_page" else FileStatus.UNMATCHED
    file = await _file(
        session,
        tmp_path,
        show_id=show.id,
        episode_id=ep.id,
        status=status,
        error_message="move failed",
    )
    ep.file_tracked = True

    if unlink == "episode_page":
        await clear_episode_file_tracking(show.id, ep.id, db_session=session)
    else:
        await relink_episode(session, file, None)

    assert (file.status, file.error_message) == (FileStatus.UNMATCHED, None)


async def test_a_rematch_that_finds_the_episode_sends_a_held_file_on(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path)
    ep = await _episode(session, show, 3)
    file = await _file(
        session,
        tmp_path,
        show_id=show.id,
        status=FileStatus.UNMATCHED,
        matched_by=MatchedBy.MANUAL,
        error_message="No S02E03",
    )

    await ShowRematchOrchestrator._restore_tracking_and_relink(
        MagicMock(session=session), show.id, {}
    )

    assert (file.status, file.episode_id, file.error_message) == (FileStatus.MATCHED, ep.id, None)


async def test_resolving_an_orphan_restores_the_numbers_of_a_moved_file(
    session: AsyncSession, tmp_path: Path
) -> None:
    show = await _show(session, tmp_path)
    ep = await _episode(session, show, 3)
    file = await _file(
        session,
        tmp_path,
        show_id=show.id,
        status=FileStatus.ROUTED,
        parsed_season=None,
        parsed_episode=None,
    )
    orphan = OrphanedTrackingRecord(
        show_id=show.id,
        downloaded_file_id=file.id,
        tracked_source="match",
        old_season_number=2,
        old_episode_number=3,
    )
    session.add(orphan)
    await session.flush()

    await resolve_orphan(orphan.id, OrphanResolveRequest(episode_id=ep.id), db_session=session)

    assert (file.status, file.parsed_season, file.parsed_episode) == (FileStatus.ROUTED, 2, 3)


@pytest.mark.parametrize("season", [2, None])
async def test_a_group_switch_does_not_strand_an_interrupted_move(
    session: AsyncSession, tmp_path: Path, season: int | None
) -> None:
    show = await _show(session, tmp_path)
    ep = await _episode(session, show, 3)
    file = await _file(
        session,
        tmp_path,
        show_id=show.id,
        episode_id=ep.id,
        status=FileStatus.ROUTING,
        parsed_season=season,
    )
    dest = tmp_path / "show" / "Season 02" / _NAME
    dest.parent.mkdir(parents=True)
    Path(file.local_path or "").replace(dest)
    tmdb = MagicMock()
    tmdb.get_episode_group = AsyncMock(return_value={"name": "g", "groups": []})

    await TMDBOrchestrator(session, tmdb).apply_episode_group(show, "g")
    await _router(session, tmp_path).run()

    assert (file.status, file.local_path) == (FileStatus.ROUTED, str(dest))


async def test_assigning_several_files_refreshes_the_show_once(
    session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    show = await _show(session, tmp_path)
    refresher = MagicMock()
    refresher.refresh_episodes = AsyncMock(return_value=False)
    monkeypatch.setattr(
        "jidou.orchestrators.manual_match_orchestrator.TMDBEpisodeRefresher",
        lambda *_: refresher,
    )

    for number in (3, 4):
        file = await _file(
            session,
            tmp_path,
            name=f"Example Show S02E0{number}.mkv",
            status=FileStatus.UNMATCHED,
            parsed_season=None,
            parsed_episode=None,
        )
        await ManualMatchOrchestrator(session, MagicMock()).match(
            file, FileMatchRequest(show_id=show.id)
        )

    refresher.refresh_episodes.assert_awaited_once()
