"""``GET /files?parsed_show_name=`` against a real PostgreSQL.

Skipped unless ``JIDOU_TEST_PG_URL`` names an asyncpg URL of a throwaway
database already migrated to ``alembic upgrade head``. Every test runs inside
one outer transaction that is rolled back afterwards.
"""

import os
from collections.abc import AsyncIterator

import pytest
from fastapi import Response
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from jidou.api.routes.files import list_files
from jidou.models.downloaded_file import DownloadedFile, FileStatus

_PG_URL = os.environ.get("JIDOU_TEST_PG_URL")

pytestmark = pytest.mark.skipif(
    not _PG_URL,
    reason="JIDOU_TEST_PG_URL is not set (needs a throwaway PostgreSQL migrated to head)",
)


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


def _file(name: str, parsed: str | None, status: FileStatus) -> DownloadedFile:
    """Build an unflushed file row with the given parsed show name."""
    return DownloadedFile(
        original_filename=name,
        remote_path=f"/r/{name}",
        status=status,
        file_size=0,
        parsed_show_name=parsed,
    )


async def _list(db: AsyncSession, **kwargs: object) -> tuple[list[DownloadedFile], str]:
    """Call the route function directly with every default spelled out."""
    response = Response()
    params: dict[str, object] = {
        "status": None,
        "show_id": None,
        "search": None,
        "show_ignored": False,
        "duplicates_only": False,
        "parsed_show_name": None,
        "limit": 50,
        "offset": 0,
    }
    params.update(kwargs)
    rows = await list_files(response=response, db_session=db, **params)  # type: ignore[arg-type]
    return rows, response.headers["x-total-count"]


async def test_pg_parsed_show_name_matches_case_and_whitespace_only(session: AsyncSession) -> None:
    """Names differing only by case or edge spaces match; other names and nulls do not."""
    session.add_all(
        [
            _file("a.mkv", "Harbor Lights", FileStatus.UNMATCHED),
            _file("b.mkv", "  harbor lights ", FileStatus.UNMATCHED),
            _file("c.mkv", "Harbour Lights", FileStatus.UNMATCHED),
            _file("d.mkv", None, FileStatus.UNMATCHED),
            _file("e.mkv", "Harbor Lights", FileStatus.ROUTED),
        ]
    )
    await session.flush()

    rows, total = await _list(session, status="unmatched", parsed_show_name="  HARBOR LIGHTS ")

    assert sorted(r.original_filename for r in rows) == ["a.mkv", "b.mkv"]
    assert total == "2"


async def test_pg_parsed_show_name_honors_limit_offset_and_total(session: AsyncSession) -> None:
    """Paging applies after the filter, and the total counts every match."""
    session.add_all(
        [_file(f"{n}.mkv", "Harbor Lights", FileStatus.UNMATCHED) for n in "abc"]
        + [_file("z.mkv", "Other Show", FileStatus.UNMATCHED)]
    )
    await session.flush()

    rows, total = await _list(session, parsed_show_name="harbor lights", limit=1, offset=1)

    assert len(rows) == 1
    assert rows[0].parsed_show_name == "Harbor Lights"
    assert total == "3"
