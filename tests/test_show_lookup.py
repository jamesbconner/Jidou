"""Tests for jidou.services.show_lookup."""

from unittest.mock import AsyncMock, MagicMock

from sqlalchemy.dialects import postgresql

from jidou.models.show import Show
from jidou.services.show_lookup import find_show_by_exact_name, find_show_by_name


def _mock_result(value: object) -> MagicMock:
    result = MagicMock()
    result.scalars.return_value.first.return_value = value
    return result


async def test_alias_containment_hit_short_circuits() -> None:
    """An alias-array hit returns immediately, without a title query."""
    show = MagicMock()
    session = AsyncMock()
    session.execute = AsyncMock(return_value=_mock_result(show))

    result = await find_show_by_name(session, "Attack on Titan")

    assert result is show
    session.execute.assert_awaited_once()


async def test_alias_query_also_matches_season_alias_keys() -> None:
    """The one alias query covers flat aliases and season-alias keys."""
    session = AsyncMock()
    session.execute = AsyncMock(return_value=_mock_result(MagicMock()))

    await find_show_by_name(session, "Example Show - Example Arc-hen")

    stmt = session.execute.await_args.args[0]
    sql = str(stmt.compile(dialect=postgresql.dialect()))
    assert "season_aliases" in sql
    assert " ? " in sql  # JSONB has_key
    session.execute.assert_awaited_once()


async def test_exact_title_hit_when_alias_misses() -> None:
    """fuzzy=False: alias miss falls through to an exact title match."""
    show = MagicMock()
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[_mock_result(None), _mock_result(show)])

    result = await find_show_by_name(session, "Attack on Titan", fuzzy=False)

    assert result is show
    assert session.execute.await_count == 2


async def test_exact_title_miss_returns_none_without_substring_query() -> None:
    """fuzzy=False never issues a substring query — exactly 2 queries, then None."""
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[_mock_result(None), _mock_result(None)])

    result = await find_show_by_name(session, "Daredevil", fuzzy=False)

    assert result is None
    assert session.execute.await_count == 2


async def test_franchise_prefix_false_positive_uses_equality_not_substring() -> None:
    """Regression: "Daredevil" must not resolve to "Daredevil: Born Again".

    Verifies structurally (not just behaviorally) that the non-fuzzy title
    query is an equality comparison, not an ILIKE substring match — so a
    shorter search term can never match a longer title that merely contains it.
    """
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[_mock_result(None), _mock_result(None)])

    await find_show_by_name(session, "Daredevil", fuzzy=False)

    title_stmt = session.execute.await_args_list[1].args[0]
    compiled = str(title_stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "LIKE" not in compiled.upper()
    assert "=" in compiled


async def test_fuzzy_substring_hit_when_alias_misses() -> None:
    """fuzzy=True: alias miss falls through to a substring title match."""
    show = MagicMock()
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[_mock_result(None), _mock_result(show)])

    result = await find_show_by_name(session, "Daredevil", fuzzy=True)

    assert result is show
    assert session.execute.await_count == 2
    title_stmt = session.execute.await_args_list[1].args[0]
    compiled = str(title_stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "LIKE" in compiled.upper()


async def test_fuzzy_substring_miss_returns_none() -> None:
    """fuzzy=True still returns None when neither alias nor substring hits."""
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[_mock_result(None), _mock_result(None)])

    result = await find_show_by_name(session, "Totally Unknown Show", fuzzy=True)

    assert result is None
    assert session.execute.await_count == 2


async def test_fuzzy_substring_query_orders_exact_match_first() -> None:
    """Regression test: when a fuzzy substring match hits more than one show
    (e.g. "Daredevil" also matches "Daredevil: Born Again"), the exact title
    match must sort first rather than whichever row happens to have the
    lowest id, which is unrelated to which match is correct.

    Verified structurally against the compiled SQL, since the mocked session
    can't exercise real multi-row ordering.
    """
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[_mock_result(None), _mock_result(None)])

    await find_show_by_name(session, "Daredevil", fuzzy=True)

    title_stmt = session.execute.await_args_list[1].args[0]
    compiled = str(title_stmt.compile(compile_kwargs={"literal_binds": True}))
    order_by_clause = compiled.upper().split("ORDER BY", 1)[1]
    # The exact-match tiebreaker must precede id in the ORDER BY clause.
    assert "LOWER" in order_by_clause
    assert order_by_clause.index("LOWER") < order_by_clause.index("SHOWS.ID")


async def test_fuzzy_and_exact_are_mutually_exclusive_not_stacked() -> None:
    """A single lookup issues exactly one title query — never both exact and fuzzy.

    Exact and fuzzy are alternatives, not stacked fallback tiers: a substring
    match already covers the exact case, so running both would be a wasted query.
    """
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[_mock_result(None), _mock_result(None)])

    await find_show_by_name(session, "Show", fuzzy=True)

    assert session.execute.await_count == 2


async def test_find_show_by_tmdb_id_filters_on_tmdb_id() -> None:
    """The lookup filters on ``shows.tmdb_id`` and returns the single match (or None)."""
    from jidou.services.show_lookup import find_show_by_tmdb_id

    show = MagicMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = show
    session = AsyncMock()
    session.execute = AsyncMock(return_value=result)

    assert await find_show_by_tmdb_id(session, 42) is show
    stmt = session.execute.await_args.args[0]
    assert "shows.tmdb_id" in str(stmt.whereclause)
    assert stmt.whereclause.right.value == 42


def _arc_show(season_aliases: dict[str, int] | None) -> Show:
    return Show(tmdb_id=1, title="Example Show", media_type="tv", season_aliases=season_aliases)


async def test_arc_only_season_name_finds_show_through_its_prefix() -> None:
    """Regression: a season name stored as just the arc title still finds the show.

    Full-name alias and title queries miss; the "<prefix> - " split then looks the
    prefix up exactly and accepts the show because the label is one of its season names.
    """
    show = _arc_show({"example arc-hen": 2})
    session = AsyncMock()
    session.execute = AsyncMock(
        side_effect=[
            _mock_result(None),  # full name: alias / season-name key
            _mock_result(None),  # full name: title (fuzzy)
            _mock_result(None),  # prefix: alias / season-name key
            _mock_result(show),  # prefix: exact title
        ]
    )

    result = await find_show_by_name(session, "Example Show - Example Arc-hen", fuzzy=True)

    assert result is show


async def test_prefix_show_without_that_season_name_is_not_returned() -> None:
    """A prefix hit alone is not enough; the label must be one of the show's season names."""
    show = _arc_show({"another arc": 3})
    session = AsyncMock()
    session.execute = AsyncMock(
        side_effect=[_mock_result(None), _mock_result(None), _mock_result(None), _mock_result(show)]
    )

    result = await find_show_by_name(session, "Example Show - Example Arc-hen", fuzzy=True)

    assert result is None


async def test_name_without_separator_issues_no_prefix_queries() -> None:
    """A plain name that misses costs exactly the two queries it always did."""
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[_mock_result(None), _mock_result(None)])

    assert await find_show_by_name(session, "Example Show", fuzzy=True) is None
    assert session.execute.await_count == 2


async def test_exact_name_lookup_is_one_query_over_title_and_aliases_only() -> None:
    """Regression: a season-name key on another show must not hide a real title match.

    ``find_show_by_name`` stops at the first show whose ``season_aliases`` has the
    key; the exact lookup never consults season names, so the title match wins.
    """
    show = MagicMock()
    session = AsyncMock()
    session.execute = AsyncMock(return_value=_mock_result(show))

    result = await find_show_by_exact_name(session, "Example Arc-hen")

    assert result is show
    session.execute.assert_awaited_once()
    stmt = session.execute.await_args.args[0]
    where = str(stmt.whereclause.compile(dialect=postgresql.dialect()))
    assert "season_aliases" not in where
    assert "LIKE" not in where.upper()
    assert "lower(shows.title)" in where
    assert "shows.aliases" in where


async def test_exact_name_lookup_miss_returns_none_after_one_query() -> None:
    session = AsyncMock()
    session.execute = AsyncMock(return_value=_mock_result(None))

    assert await find_show_by_exact_name(session, "Nothing Here") is None
    session.execute.assert_awaited_once()
