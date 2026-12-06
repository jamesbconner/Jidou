"""Tests for the shared show data-quality counts and the aired-untracked predicate."""

from datetime import date
from unittest.mock import AsyncMock

from sqlalchemy.dialects import postgresql

from jidou.services.data_quality import ShowDataQuality, count_show_data_quality
from jidou.services.missing_episodes import aired_untracked_conditions


async def test_count_show_data_quality_maps_each_scalar() -> None:
    """Each scalar lands in its own field, in the helper's documented call order."""
    session = AsyncMock()
    session.scalar.side_effect = [3, 4, 5, 6, 7]

    result = await count_show_data_quality(session)

    assert result == ShowDataQuality(no_path=3, no_content_type=4, no_episodes=5, orphan=6, total=7)


async def test_count_show_data_quality_treats_none_as_zero() -> None:
    """A query that yields ``None`` (empty table) reports 0."""
    session = AsyncMock()
    session.scalar.return_value = None

    result = await count_show_data_quality(session)

    assert result == ShowDataQuality(no_path=0, no_content_type=0, no_episodes=0, orphan=0, total=0)


def test_aired_untracked_conditions_shape() -> None:
    """The predicate excludes Specials, requires an air date before today, and untracked."""
    conditions = aired_untracked_conditions(date(2026, 12, 6))

    sql = " AND ".join(
        str(c.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        for c in conditions
    )
    assert "season_number != 0" in sql
    assert "air_date < '2026-12-06'" in sql
    assert "file_tracked IS false" in sql
