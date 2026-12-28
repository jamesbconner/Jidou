"""A link the user cleared or set by hand is not redone by the automatic matcher.

Skipped unless ``JIDOU_TEST_PG_URL`` names an asyncpg URL of a throwaway
database already migrated to ``alembic upgrade head``. Every test runs inside
one outer transaction that is rolled back afterwards.
"""

import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from jidou.api.routes.orphans import resolve_orphan
from jidou.api.routes.show_episodes import clear_episode_file_tracking
from jidou.api.routes.show_local_files import scan_show_local_files
from jidou.models.downloaded_file import DownloadedFile, FileStatus, MatchedBy
from jidou.models.episode import Episode
from jidou.models.orphan import OrphanedTrackingRecord
from jidou.models.show import Show
from jidou.orchestrators.manual_match_orchestrator import ManualMatchOrchestrator
from jidou.orchestrators.parse_orchestrator import ParseOrchestrator
from jidou.schemas.file_schema import FileMatchRequest
from jidou.schemas.orphan_schema import OrphanResolveRequest
from jidou.services.file_relink import reassign_show, relink_episode
from jidou.services.path_transport import encode_path_bytes

_PG_URL = os.environ.get("JIDOU_TEST_PG_URL")

pytestmark = [
    pytest.mark.skipif(
        not _PG_URL,
        reason="JIDOU_TEST_PG_URL is not set (needs a throwaway PostgreSQL migrated to head)",
    ),
    pytest.mark.usefixtures("any_media_folder"),
]

_NAME = "Example Show S02E01.mkv"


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
    show = Show(tmdb_id=990102, title="Example Show", media_type="tv", local_path=str(root))
    db.add(show)
    await db.flush()
    episodes = [
        Episode(show_id=show.id, tmdb_id=991200 + n, season_number=2, episode_number=n, name="e")
        for n in (1, 2)
    ]
    db.add_all(episodes)
    await db.flush()
    return show, episodes[0], episodes[1]


async def _linked(db: AsyncSession, show: Show, ep: Episode, **kw: object) -> DownloadedFile:
    """Insert a routed file linked to *ep* by the automatic matcher."""
    values: dict[str, object] = {
        "show_id": show.id,
        "episode_id": ep.id,
        "original_filename": _NAME,
        "remote_path": f"/remote/{_NAME}",
        "local_path": f"{show.local_path}/Season 02/{_NAME}",
        "status": FileStatus.ROUTED,
        "matched_by": MatchedBy.HEURISTIC,
        "parsed_season": 2,
        "parsed_episode": 1,
        "file_size": 0,
    }
    values.update(kw)
    row = DownloadedFile(**values)
    db.add(row)
    ep.file_tracked = True
    await db.flush()
    return row


async def _parse(db: AsyncSession) -> None:
    await ParseOrchestrator(db).run()


async def test_parse_leaves_a_file_cleared_from_its_episode(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, ep, _ = await _show(session, tmp_path)
    row = await _linked(session, show, ep, duplicate_of_file_id=None)

    await clear_episode_file_tracking(show.id, ep.id, db_session=session)
    await _parse(session)

    assert (row.episode_id, row.status) == (None, FileStatus.UNMATCHED)
    assert (row.matched_by, row.parsed_season, row.parsed_episode) == (MatchedBy.MANUAL, None, None)
    assert ep.file_tracked is False


async def test_clearing_keeps_a_missing_file_missing(session: AsyncSession, tmp_path: Path) -> None:
    show, ep, _ = await _show(session, tmp_path)
    row = await _linked(session, show, ep, status=FileStatus.MISSING)

    await clear_episode_file_tracking(show.id, ep.id, db_session=session)

    assert row.status == FileStatus.MISSING


async def test_parse_still_matches_a_file_nobody_decided_about(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, ep, _ = await _show(session, tmp_path)
    row = await _linked(
        session, show, ep, episode_id=None, matched_by=None, status=FileStatus.UNMATCHED
    )
    ep.file_tracked = False

    await _parse(session)

    assert (row.episode_id, row.status) == (ep.id, FileStatus.MATCHED)


@pytest.mark.parametrize("action", ["unlink", "relink", "move show"])
async def test_hand_edits_are_recorded_as_manual(
    session: AsyncSession, tmp_path: Path, action: str
) -> None:
    show, ep, other = await _show(session, tmp_path)
    row = await _linked(session, show, ep)

    if action == "unlink":
        await relink_episode(session, row, None)
    elif action == "relink":
        await relink_episode(session, row, other.id)
    else:
        await reassign_show(session, row, None, keep_episode=False, keep_error=False)

    assert row.matched_by == MatchedBy.MANUAL


async def test_resolving_an_orphan_is_recorded_as_manual(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, ep, _ = await _show(session, tmp_path)
    row = await _linked(session, show, ep, episode_id=None)
    ep.file_tracked = False
    orphan = OrphanedTrackingRecord(
        show_id=show.id,
        tracked_filename=_NAME,
        tracked_source="match",
        downloaded_file_id=row.id,
        old_season_number=2,
        old_episode_number=1,
    )
    session.add(orphan)
    await session.flush()

    await resolve_orphan(orphan.id, OrphanResolveRequest(episode_id=ep.id), db_session=session)

    assert row.matched_by == MatchedBy.MANUAL


async def test_retry_auto_match_lets_parse_take_the_file_again(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, ep, _ = await _show(session, tmp_path)
    row = await _linked(session, show, ep)
    await clear_episode_file_tracking(show.id, ep.id, db_session=session)

    orchestrator = ManualMatchOrchestrator(session, tmdb=None, llm=None)  # type: ignore[arg-type]
    await orchestrator.match(row, FileMatchRequest())
    await _parse(session)

    assert (row.episode_id, row.status) == (ep.id, FileStatus.MATCHED)


@pytest.mark.parametrize(("matched_by", "cleared"), [(MatchedBy.MANUAL, True), (None, False)])
async def test_scan_says_which_files_the_user_cleared(
    session: AsyncSession, tmp_path: Path, matched_by: MatchedBy | None, cleared: bool
) -> None:
    show, ep, _ = await _show(session, tmp_path)
    path = tmp_path / "Season 02" / _NAME
    path.parent.mkdir()
    path.write_bytes(b"video")
    await _linked(
        session,
        show,
        ep,
        episode_id=None,
        matched_by=matched_by,
        status=FileStatus.UNMATCHED,
        local_path=encode_path_bytes(str(path)),
    )
    ep.file_tracked = False

    (result,) = await scan_show_local_files(show.id, db_session=session, llm=None)

    assert result.cleared_by_user is cleared


async def test_scan_lets_a_replacement_take_the_episode_of_a_cleared_file(
    session: AsyncSession, tmp_path: Path
) -> None:
    show, ep, _ = await _show(session, tmp_path)
    season = tmp_path / "Season 02"
    season.mkdir()
    # The cleared file sorts first, so it is scanned before its replacement.
    bad, good = season / "Example Show S02E01 [bad].mkv", season / "Example Show S02E01 [good].mkv"
    bad.write_bytes(b"video")
    good.write_bytes(b"video")
    await _linked(
        session,
        show,
        ep,
        episode_id=None,
        matched_by=MatchedBy.MANUAL,
        status=FileStatus.UNMATCHED,
        original_filename=bad.name,
        remote_path=f"/remote/{bad.name}",
        local_path=encode_path_bytes(str(bad)),
    )
    ep.file_tracked = False

    results = await scan_show_local_files(show.id, db_session=session, llm=None)

    assert [(r.filename, r.status) for r in results] == [
        (bad.name, "matched"),
        (good.name, "matched"),
    ]
