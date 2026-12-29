"""Scan Local Files and manual match look episodes up the way Parse does.

Skipped unless ``JIDOU_TEST_PG_URL`` names an asyncpg URL of a throwaway
database already migrated to ``alembic upgrade head``. Every test runs inside
one outer transaction that is rolled back afterwards.
"""

import os
from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from jidou.api.routes.show_local_files import scan_show_local_files
from jidou.models.downloaded_file import DownloadedFile, FileStatus
from jidou.models.episode import Episode
from jidou.models.show import Show
from jidou.orchestrators import _episode_refresh
from jidou.orchestrators.manual_match_orchestrator import ManualMatchOrchestrator
from jidou.schemas.file_schema import FileMatchRequest
from jidou.schemas.show_schema import ScannedFileMatch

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


class _Refresher:
    """Stands in for TMDB: adds *new* episodes the first time it is asked."""

    def __init__(self, db: AsyncSession, new: list[tuple[int, int]]) -> None:
        self.db = db
        self.new = new
        self.calls = 0

    async def refresh_episodes(self, show: Show) -> bool:
        self.calls += 1
        added, self.new = self.new, []
        for season, number in added:
            await _episode(self.db, show, season, number)
        return bool(added)


@pytest.fixture
def refresher(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> _Refresher:
    """Replace the TMDB refresher behind the shared cooldown with a local one."""
    stub = _Refresher(session, [])
    monkeypatch.setattr(_episode_refresh, "TMDBEpisodeRefresher", lambda *_: stub)
    monkeypatch.setattr(_episode_refresh, "recent_refreshes", {})
    return stub


async def _show(db: AsyncSession, root: Path, **kw: object) -> Show:
    show = Show(tmdb_id=990003, title="Example Show", media_type="tv", local_path=str(root), **kw)
    db.add(show)
    await db.flush()
    return show


async def _episode(
    db: AsyncSession, show: Show, season: int, number: int, absolute: int | None = None
) -> Episode:
    episode = Episode(
        show_id=show.id,
        tmdb_id=991000 + season * 100 + number,
        season_number=season,
        episode_number=number,
        absolute_episode_number=absolute,
        name="e",
    )
    db.add(episode)
    await db.flush()
    return episode


def _media(root: Path, relative: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"video")


async def _scan(db: AsyncSession, show: Show) -> list[ScannedFileMatch]:
    return await scan_show_local_files(show.id, db_session=db, llm=None, tmdb=MagicMock())


def _numbers(row: ScannedFileMatch) -> tuple[int, int] | None:
    return None if row.episode is None else (row.episode.season_number, row.episode.episode_number)


async def test_scan_refreshes_once_to_find_newly_aired_episodes(
    session: AsyncSession, tmp_path: Path, refresher: _Refresher
) -> None:
    show = await _show(session, tmp_path)
    await _episode(session, show, 2, 1)
    refresher.new = [(2, 2), (2, 3)]
    for number in (1, 2, 3, 4):
        _media(tmp_path, f"Season 2/Example Show S02E0{number}.mkv")

    rows = await _scan(session, show)

    assert [_numbers(row) for row in rows] == [(2, 1), (2, 2), (2, 3), None]
    assert refresher.calls == 1


async def test_scan_does_not_refresh_when_every_file_is_found(
    session: AsyncSession, tmp_path: Path, refresher: _Refresher
) -> None:
    show = await _show(session, tmp_path)
    await _episode(session, show, 2, 1)
    _media(tmp_path, "Season 2/Example Show S02E01.mkv")

    await _scan(session, show)

    assert refresher.calls == 0


async def test_scan_refreshes_before_reading_a_number_as_absolute(
    session: AsyncSession, tmp_path: Path, refresher: _Refresher
) -> None:
    show = await _show(session, tmp_path)
    await _episode(session, show, 2, 1, absolute=3)
    refresher.new = [(1, 3)]
    _media(tmp_path, "Season 1/Example Show S01E03.mkv")

    rows = await _scan(session, show)

    assert [_numbers(row) for row in rows] == [(1, 3)]


async def _held(db: AsyncSession, name: str, season: int | None, episode: int) -> DownloadedFile:
    file = DownloadedFile(
        original_filename=name,
        remote_path=f"/remote/{name}",
        status=FileStatus.UNMATCHED,
        file_size=0,
        parsed_season=season,
        parsed_episode=episode,
    )
    db.add(file)
    await db.flush()
    return file


async def _resolve(
    db: AsyncSession, file: DownloadedFile, show: Show, roots: tuple[str, ...] = ()
) -> None:
    orchestrator = ManualMatchOrchestrator(db, MagicMock(), remote_roots=roots)
    await orchestrator.match(file, FileMatchRequest(show_id=show.id))


async def test_resolve_follows_an_episode_group_remap(
    session: AsyncSession, tmp_path: Path, refresher: _Refresher
) -> None:
    show = await _show(session, tmp_path, episode_group_map={"6": {"2": {"3": [1, 15]}}})
    target = await _episode(session, show, 1, 15)
    file = await _held(session, "Example Show S02E03.mkv", 2, 3)

    await _resolve(session, file, show)

    assert (file.status, file.episode_id) == (FileStatus.MATCHED, target.id)
    assert (file.parsed_season, file.parsed_episode) == (1, 15)


@pytest.mark.parametrize("season", [None, 1])
async def test_resolve_reads_an_absolute_number(
    session: AsyncSession, tmp_path: Path, refresher: _Refresher, season: int | None
) -> None:
    show = await _show(session, tmp_path)
    target = await _episode(session, show, 2, 5, absolute=30)
    name = "Example Show - 30.mkv" if season is None else "Example Show S01E30.mkv"
    file = await _held(session, name, season, 30)

    await _resolve(session, file, show)

    assert file.episode_id == target.id
    assert (file.parsed_season, file.parsed_episode) == (2, 5)


async def test_resolve_reads_an_absolute_number_under_a_season_folder(
    session: AsyncSession, tmp_path: Path, refresher: _Refresher
) -> None:
    show = await _show(session, tmp_path)
    target = await _episode(session, show, 2, 5, absolute=30)
    file = await _held(session, "Example Show - 30.mkv", 2, 30)
    file.remote_path = "/remote/Example Show/Season 2/Example Show - 30.mkv"

    await _resolve(session, file, show, roots=("/remote",))

    assert file.episode_id == target.id


async def test_resolve_never_reads_a_stated_later_season_as_absolute(
    session: AsyncSession, tmp_path: Path, refresher: _Refresher
) -> None:
    show = await _show(session, tmp_path)
    await _episode(session, show, 2, 5, absolute=14)
    file = await _held(session, "Example Show S02E14.mkv", 2, 14)

    await _resolve(session, file, show)

    assert (file.status, file.episode_id) == (FileStatus.UNMATCHED, None)
    assert refresher.calls == 1


@pytest.mark.parametrize(
    "name", ["Example Show S2 - 14", "Example Show Season 2 - 14", "Example Show 2nd Season - 14"]
)
async def test_resolve_keeps_every_spelling_of_a_stated_later_season(
    session: AsyncSession, tmp_path: Path, refresher: _Refresher, name: str
) -> None:
    show = await _show(session, tmp_path)
    await _episode(session, show, 2, 2, absolute=14)
    file = await _held(session, f"{name}.mkv", 2, 14)
    file.remote_path = f"/remote/Example Show/Season 2/{name}.mkv"

    await _resolve(session, file, show, roots=("/remote",))

    assert (file.status, file.episode_id) == (FileStatus.UNMATCHED, None)


async def test_changing_the_show_reads_the_filename_numbers_again(
    session: AsyncSession, tmp_path: Path, refresher: _Refresher
) -> None:
    wrong = await _show(session, tmp_path)
    await _episode(session, wrong, 2, 5, absolute=30)
    right = Show(tmdb_id=990004, title="Other Show", media_type="tv", local_path=str(tmp_path))
    session.add(right)
    await session.flush()
    target = Episode(
        show_id=right.id,
        tmdb_id=992000,
        season_number=1,
        episode_number=30,
        name="e",
    )
    session.add(target)
    await session.flush()
    file = await _held(session, "Example Show - 30.mkv", None, 30)
    await _resolve(session, file, wrong)
    assert (file.parsed_season, file.parsed_episode) == (2, 5)

    await _resolve(session, file, right)

    assert file.episode_id == target.id


async def test_scan_saves_refreshed_episodes_before_matching_on(
    session: AsyncSession,
    tmp_path: Path,
    refresher: _Refresher,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    show = await _show(session, tmp_path)
    refresher.new = [(2, 2)]
    _media(tmp_path, "Season 2/Example Show S02E02.mkv")
    commit = AsyncMock(wraps=session.commit)
    monkeypatch.setattr(session, "commit", commit)

    await _scan(session, show)

    commit.assert_awaited_once()


async def test_scan_refreshes_before_matching_a_title_only_file(
    session: AsyncSession, tmp_path: Path, refresher: _Refresher
) -> None:
    show = await _show(session, tmp_path)
    _media(tmp_path, "Season 2/Example Show - The New One.mkv")
    llm = MagicMock()
    llm.is_available.return_value = True
    llm.complete = AsyncMock(return_value=None)

    await scan_show_local_files(show.id, db_session=session, llm=llm, tmdb=MagicMock())

    assert refresher.calls == 1
