"""How ParseOrchestrator looks an episode up once it knows the show and numbers."""

from unittest.mock import AsyncMock, MagicMock, patch

from jidou.models.downloaded_file import FileStatus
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


async def test_an_absolute_number_resolves_within_the_declared_season() -> None:
    """``S02E30`` that TMDB numbers S02E05 resolves by absolute number, staying in season 2."""
    file = _make_file(filename="Show.S02E30.mkv")
    show = _make_show()
    show.media_type = "tv"
    hit = MagicMock(id=7, season_number=2, episode_number=5)

    async def lookup(_session: object, _show_id: int, season: int | None, _ep: int) -> object:
        return hit if season is None else None

    session, _ = _recording_parse_session([file])
    with (
        patch(f"{_MOD}.parse_filename", AsyncMock(return_value=_parsed(season=2, episode=30))),
        patch(f"{_MOD}.find_show_by_name", AsyncMock(return_value=show)),
        patch(_LOOKUP, lookup),
        patch(f"{_MOD}.find_duplicate_original", AsyncMock(return_value=None)),
        patch(f"{_MOD}.dismiss_orphans_for_file", AsyncMock()),
    ):
        await ParseOrchestrator(session).run()

    assert (file.episode_id, file.parsed_season, file.status) == (7, 2, FileStatus.MATCHED)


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
