"""How ParseOrchestrator looks an episode up once it knows the show and numbers."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from jidou.models.downloaded_file import FileStatus, MatchedBy
from jidou.orchestrators.parse_orchestrator import ParseOrchestrator
from tests.test_orchestrators.test_match_orchestrator import (
    _llm,
    _make_file,
    _make_show,
    _parsed,
    _recording_parse_session,
)

_MOD = "jidou.orchestrators.parse_orchestrator"
_LOOKUP = "jidou.services.episode_file_matching.resolve_episode"


async def test_episodes_are_refreshed_before_the_llm_is_asked() -> None:
    file = _make_file(filename="Show.S02E01.mkv")
    show = _make_show()
    show.media_type = "tv"
    calls: list[str] = []

    async def refresh(_show: object) -> bool:
        calls.append("refresh")
        return True

    async def ask(*_args: object, **_kwargs: object) -> tuple[None, None, None]:
        calls.append("llm")
        return None, None, None

    refresher = MagicMock()
    refresher.refresh_episodes = refresh
    session, _ = _recording_parse_session([file])
    with (
        patch(f"{_MOD}.parse_filename", AsyncMock(return_value=_parsed(season=2, episode=1))),
        patch(f"{_MOD}.find_show_by_name", AsyncMock(return_value=show)),
        patch(_LOOKUP, AsyncMock(return_value=None)),
        patch(f"{_MOD}.llm_match_episode", ask),
    ):
        await ParseOrchestrator(session, llm=_llm(), episode_refresher=refresher).run()

    assert calls == ["refresh", "llm"]


async def test_an_absolute_hit_under_season_one_is_routed_to_its_real_season() -> None:
    """``S01E30`` that is really S03E06 must not be filed under Season 01."""
    file = _make_file(filename="Show.S01E30.mkv")
    show = _make_show()
    show.media_type = "tv"
    hit = MagicMock(id=8, season_number=3, episode_number=6)

    async def lookup(_session: object, _show_id: int, season: int | None, _ep: int) -> object:
        return hit if season is None else None

    session, _ = _recording_parse_session([file])
    with (
        patch(f"{_MOD}.parse_filename", AsyncMock(return_value=_parsed(season=1, episode=30))),
        patch(f"{_MOD}.find_show_by_name", AsyncMock(return_value=show)),
        patch(_LOOKUP, lookup),
        patch(f"{_MOD}.find_duplicate_original", AsyncMock(return_value=None)),
        patch(f"{_MOD}.dismiss_orphans_for_file", AsyncMock()),
    ):
        await ParseOrchestrator(session).run()

    assert (file.episode_id, file.parsed_season, file.parsed_episode) == (8, 3, 6)


async def _parse_one_file(
    season: int | None,
    episode: int,
    lookup: object,
    *,
    path: str | None = None,
    refresher: MagicMock | None = None,
    show_name: str = "Test Show",
) -> MagicMock:
    """Run one Parse pass with the parser and episode lookup scripted."""
    file = _make_file(filename="Show.mkv")
    if path is not None:
        file.remote_path = path
    show = _make_show()
    show.media_type = "tv"
    session, _ = _recording_parse_session([file])
    parsed = _parsed(show_name=show_name, season=season, episode=episode)
    with (
        patch(f"{_MOD}.parse_filename", AsyncMock(return_value=parsed)),
        patch(f"{_MOD}.find_show_by_name", AsyncMock(return_value=show)),
        patch(_LOOKUP, lookup),
        patch(f"{_MOD}.find_duplicate_original", AsyncMock(return_value=None)),
        patch(f"{_MOD}.dismiss_orphans_for_file", AsyncMock()),
    ):
        orch = ParseOrchestrator(session, episode_refresher=refresher, remote_roots=("/",))
        await orch.run()
    return file


def _rows(rows: dict[tuple[int | None, int], MagicMock]) -> object:
    async def lookup(_session: object, _show_id: int, season: int | None, ep: int) -> object:
        return rows.get((season, ep))

    return lookup


def _row(ep_id: int, season: int, number: int) -> MagicMock:
    return MagicMock(id=ep_id, season_number=season, episode_number=number)


async def test_a_later_season_in_the_filename_is_never_read_as_an_absolute_number() -> None:
    """``S02E14`` that is not synced must not become S02E02 (absolute 14)."""
    file = await _parse_one_file(2, 14, _rows({(None, 14): _row(2, 2, 2)}))

    assert (file.episode_id, file.status) == (None, FileStatus.UNMATCHED)


async def test_the_refresh_comes_before_the_absolute_number() -> None:
    rows: dict[tuple[int | None, int], MagicMock] = {(None, 14): _row(2, 1, 14)}

    async def refresh(_show: object) -> bool:
        rows[(1, 14)] = _row(9, 1, 14)
        return True

    refresher = MagicMock()
    refresher.refresh_episodes = refresh

    file = await _parse_one_file(1, 14, _rows(rows), refresher=refresher)

    assert file.episode_id == 9


async def test_an_absolute_hit_records_the_matched_numbers() -> None:
    file = await _parse_one_file(None, 30, _rows({(None, 30): _row(7, 2, 5)}))

    assert (file.parsed_season, file.parsed_episode) == (2, 5)


async def test_an_arc_in_a_season_one_folder_still_asks_for_a_season_name() -> None:
    file = await _parse_one_file(
        None,
        5,
        _rows({(1, 5): _row(3, 1, 5)}),
        path="/in/Test Show/Season 1/Show.mkv",
        show_name="Test Show - Second Arc",
    )

    assert (file.status, file.parsed_season) == (FileStatus.UNMATCHED, None)
    assert "Season names" in file.error_message


async def test_an_absolute_number_resolves_within_the_folder_season() -> None:
    """A bare ``30`` in ``Season 2`` that TMDB numbers S02E05 stays in season 2."""
    file = await _parse_one_file(
        None, 30, _rows({(None, 30): _row(7, 2, 5)}), path="/in/Test Show/Season 2/Show.mkv"
    )

    assert (file.episode_id, file.parsed_season, file.parsed_episode) == (7, 2, 5)


@pytest.mark.parametrize(
    ("llm_parsed", "llm_picked", "expected"),
    [
        (True, False, MatchedBy.LLM),
        (False, True, MatchedBy.LLM),
        (False, False, MatchedBy.HEURISTIC),
    ],
)
async def test_llm_is_credited_only_when_it_produced_the_result(
    llm_parsed: bool, llm_picked: bool, expected: MatchedBy
) -> None:
    """A configured LLM that failed or was never needed did not make the match."""
    file = _make_file(filename="Show.S01E01.mkv")
    show = _make_show()
    show.media_type = "tv"
    row = _row(5, 1, 1)
    session, _ = _recording_parse_session([file])
    picked = (row, 1, 1) if llm_picked else (None, None, None)
    with (
        patch(f"{_MOD}.parse_filename", AsyncMock(return_value=_parsed(llm_ok=llm_parsed))),
        patch(f"{_MOD}.find_show_by_name", AsyncMock(return_value=show)),
        patch(_LOOKUP, AsyncMock(return_value=None if llm_picked else row)),
        patch(f"{_MOD}.llm_match_episode", AsyncMock(return_value=picked)),
        patch(f"{_MOD}.find_duplicate_original", AsyncMock(return_value=None)),
        patch(f"{_MOD}.dismiss_orphans_for_file", AsyncMock()),
    ):
        await ParseOrchestrator(session, llm=_llm()).run()

    assert file.matched_by == expected
