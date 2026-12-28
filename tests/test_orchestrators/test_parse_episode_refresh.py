"""Tests for ParseOrchestrator's missing-episode handling.

A matched show whose parsed episode is absent from the episode table triggers a
TMDB episode refresh (once per show per run) and a retry. A file that still has
no episode afterwards is left UNMATCHED for manual resolution instead of being
routed to the show root as MATCHED.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from jidou.models.downloaded_file import FileStatus
from jidou.orchestrators.parse_orchestrator import ParseOrchestrator, _missing_episode_reason
from tests.test_orchestrators.test_match_orchestrator import (
    _make_file,
    _make_show,
    _parsed,
    _recording_parse_session,
)

_MOD = "jidou.orchestrators.parse_orchestrator"


def _episode(ep_id: int = 99, season: int = 3, number: int = 1) -> MagicMock:
    return MagicMock(id=ep_id, season_number=season, episode_number=number)


def _refresher(*, added: bool = True) -> MagicMock:
    refresher = MagicMock()
    refresher.refresh_episodes = AsyncMock(return_value=added)
    return refresher


def _by_number(resolve: AsyncMock):
    """Stand in for ``resolve_by_number``: one scripted answer per lookup attempt."""

    async def lookup(_session, _show_id, _map, season, episode, **_kwargs):
        ep = await resolve()
        return None if ep is None else (ep, season, episode)

    return lookup


async def _run(
    files: list,
    show: MagicMock,
    parsed_by_file: list,
    *,
    resolve_results: list,
    refresher: MagicMock | None,
    on_event: AsyncMock | None = None,
):
    """Run one parse pass with the show lookup and episode resolution scripted."""
    session, _ = _recording_parse_session(files)
    resolve = AsyncMock(side_effect=resolve_results)
    with (
        patch(f"{_MOD}.parse_filename", AsyncMock(side_effect=parsed_by_file)),
        patch(f"{_MOD}.find_show_by_name", AsyncMock(return_value=show)),
        patch(f"{_MOD}.resolve_by_number", _by_number(resolve)),
        patch(f"{_MOD}.llm_match_episode", AsyncMock(return_value=(None, None, None))),
        patch(f"{_MOD}.find_duplicate_original", AsyncMock(return_value=None)),
        patch(f"{_MOD}.dismiss_orphans_for_file", AsyncMock()),
    ):
        orch = ParseOrchestrator(session, llm=None, episode_refresher=refresher)
        result = await orch.run(on_event=on_event)
    return result, resolve


async def test_episode_miss_triggers_refresh_then_matches_when_episode_appears():
    """A new-season file matches once the refresh brings its episode in."""
    file1 = _make_file(filename="Show.S03E01.mkv")
    show = _make_show()
    show.media_type = "tv"
    refresher = _refresher(added=True)
    ep = _episode()

    result, resolve = await _run(
        [file1],
        show,
        [_parsed(season=3, episode=1)],
        resolve_results=[None, ep],
        refresher=refresher,
    )

    refresher.refresh_episodes.assert_awaited_once_with(show)
    assert resolve.await_count == 2
    assert result.files_matched == 1
    assert file1.status == FileStatus.MATCHED
    assert file1.episode_id == 99


async def test_episode_still_missing_after_refresh_leaves_file_unmatched():
    """No episode even after the refresh: UNMATCHED, show kept, reason recorded."""
    file1 = _make_file(filename="Show.S03E01.mkv")
    show = _make_show()
    show.media_type = "tv"
    refresher = _refresher(added=True)

    result, _ = await _run(
        [file1],
        show,
        [_parsed(season=3, episode=1)],
        resolve_results=[None, None],
        refresher=refresher,
    )

    assert result.files_unmatched == 1
    assert result.files_matched == 0
    assert file1.status == FileStatus.UNMATCHED
    assert file1.show_id == show.id
    assert file1.episode_id is None
    assert "S03E01" in file1.error_message


async def test_refresh_adding_nothing_skips_the_retry():
    """A refresh that brought no new episodes cannot change the answer."""
    file1 = _make_file(filename="Show.S03E01.mkv")
    show = _make_show()
    show.media_type = "tv"
    refresher = _refresher(added=False)

    result, resolve = await _run(
        [file1],
        show,
        [_parsed(season=3, episode=1)],
        resolve_results=[None],
        refresher=refresher,
    )

    refresher.refresh_episodes.assert_awaited_once()
    assert resolve.await_count == 1
    assert file1.status == FileStatus.UNMATCHED
    assert result.files_unmatched == 1


async def test_refresh_runs_once_per_show_per_run():
    """Several files of the same show share one refresh."""
    files = [_make_file(file_id=i, filename=f"Show.S03E0{i}.mkv") for i in (1, 2, 3)]
    show = _make_show()
    show.media_type = "tv"
    refresher = _refresher(added=True)
    ep = _episode()

    # file 1: miss -> refresh -> hit; files 2 and 3 resolve straight away.
    result, _ = await _run(
        files,
        show,
        [_parsed(season=3, episode=i) for i in (1, 2, 3)],
        resolve_results=[None, ep, ep, ep],
        refresher=refresher,
    )

    refresher.refresh_episodes.assert_awaited_once()
    assert result.files_matched == 3


async def test_second_miss_for_same_show_does_not_refresh_again():
    """A later miss for an already-refreshed show goes straight to UNMATCHED."""
    files = [_make_file(file_id=i, filename=f"Show.S03E0{i}.mkv") for i in (1, 2)]
    show = _make_show()
    show.media_type = "tv"
    refresher = _refresher(added=True)

    result, _ = await _run(
        files,
        show,
        [_parsed(season=3, episode=i) for i in (1, 2)],
        resolve_results=[None, None, None],
        refresher=refresher,
    )

    refresher.refresh_episodes.assert_awaited_once()
    assert result.files_unmatched == 2
    assert all(f.status == FileStatus.UNMATCHED for f in files)


async def test_no_season_and_absolute_and_season_one_fallbacks_miss_is_unmatched():
    """No season detected and both fallbacks miss: UNMATCHED with a season-specific reason."""
    file1 = _make_file(filename="Show - 25.mkv")
    show = _make_show()
    show.media_type = "tv"

    result, _ = await _run(
        [file1],
        show,
        [_parsed(season=None, episode=25)],
        resolve_results=[None],
        refresher=_refresher(added=False),
    )

    assert result.files_unmatched == 1
    assert file1.status == FileStatus.UNMATCHED
    assert "season" in file1.error_message.lower()


async def test_movie_without_episode_still_matches_and_never_refreshes():
    """Movies have no episode rows: no refresh, still MATCHED."""
    file1 = _make_file(filename="Some.Movie.2024.mkv")
    show = _make_show()
    show.media_type = "movie"
    refresher = _refresher()

    result, _ = await _run(
        [file1],
        show,
        [_parsed(season=None, episode=None, content_type="movie")],
        resolve_results=[None],
        refresher=refresher,
    )

    refresher.refresh_episodes.assert_not_awaited()
    assert result.files_matched == 1
    assert file1.status == FileStatus.MATCHED


async def test_without_refresher_a_miss_is_still_unmatched():
    """No refresher configured: skip the refresh, but never route an episode-less TV file."""
    file1 = _make_file(filename="Show.S03E01.mkv")
    show = _make_show()
    show.media_type = "tv"

    result, resolve = await _run(
        [file1],
        show,
        [_parsed(season=3, episode=1)],
        resolve_results=[None],
        refresher=None,
    )

    assert resolve.await_count == 1
    assert result.files_unmatched == 1
    assert file1.status == FileStatus.UNMATCHED


async def test_unmatched_for_missing_episode_emits_warn_event():
    """The UNMATCHED decision is visible in the event log."""
    file1 = _make_file(filename="Show.S03E01.mkv")
    show = _make_show()
    show.media_type = "tv"
    on_event = AsyncMock()

    await _run(
        [file1],
        show,
        [_parsed(season=3, episode=1)],
        resolve_results=[None],
        refresher=_refresher(added=False),
        on_event=on_event,
    )

    levels = [call.args[0] for call in on_event.await_args_list]
    assert "warn" in levels


@pytest.mark.parametrize("added", [True, False])
async def test_dry_run_never_refreshes(added):
    """Dry run performs no side effects, so no TMDB refresh."""
    file1 = _make_file(filename="Show.S03E01.mkv")
    show = _make_show()
    show.media_type = "tv"
    refresher = _refresher(added=added)
    session, _ = _recording_parse_session([file1])

    with (
        patch(f"{_MOD}.parse_filename", AsyncMock(return_value=_parsed(season=3, episode=1))),
        patch(f"{_MOD}.find_show_by_name", AsyncMock(return_value=show)),
    ):
        await ParseOrchestrator(session, llm=None, episode_refresher=refresher).run(dry_run=True)

    refresher.refresh_episodes.assert_not_awaited()


async def _dry_run(show, parsed, *, resolve_result, on_event=None):
    file1 = _make_file(filename="Show.S03E01.mkv")
    session, _ = _recording_parse_session([file1])
    resolve = AsyncMock(return_value=resolve_result)
    with (
        patch(f"{_MOD}.parse_filename", AsyncMock(return_value=parsed)),
        patch(f"{_MOD}.find_show_by_name", AsyncMock(return_value=show)),
        patch(f"{_MOD}.resolve_by_number", _by_number(resolve)),
    ):
        result = await ParseOrchestrator(session, llm=None).run(dry_run=True, on_event=on_event)
    return result, file1, resolve


async def test_dry_run_reports_unmatched_when_the_episode_is_missing():
    """Bugbot: the preview must show the new UNMATCHED outcome, not count a match."""
    show = _make_show()
    show.media_type = "tv"
    on_event = AsyncMock()

    result, file1, _ = await _dry_run(
        show, _parsed(season=3, episode=1), resolve_result=None, on_event=on_event
    )

    assert (result.files_matched, result.files_unmatched) == (0, 1)
    assert file1.status == FileStatus.DOWNLOADED  # a dry run never modifies the file
    assert any("Would leave unmatched" in call.args[1] for call in on_event.await_args_list)


async def test_dry_run_reports_match_when_the_episode_exists():
    show = _make_show()
    show.media_type = "tv"

    result, _, _ = await _dry_run(show, _parsed(season=3, episode=1), resolve_result=_episode())

    assert (result.files_matched, result.files_unmatched) == (1, 0)


async def test_dry_run_movie_skips_the_episode_lookup():
    show = _make_show()
    show.media_type = "movie"

    result, _, resolve = await _dry_run(
        show, _parsed(season=None, episode=None, content_type="movie"), resolve_result=None
    )

    resolve.assert_not_awaited()
    assert result.files_matched == 1


def _specials_show(*, sync_specials: bool, season_aliases: dict[str, int] | None) -> MagicMock:
    show = _make_show()
    show.media_type = "tv"
    show.sync_specials = sync_specials
    show.season_aliases = season_aliases
    return show


@pytest.mark.parametrize(
    ("sync_specials", "season_aliases", "expect_hint"),
    [
        (False, None, True),
        (False, {"example arc-hen": 2}, True),
        (True, None, False),
        (False, {"omake shorts": 0}, False),
    ],
    ids=["no-opt-in", "unrelated-alias", "toggle-on", "alias-zero"],
)
def test_missing_season_zero_reason_points_at_enabling_specials(
    sync_specials, season_aliases, expect_hint
):
    """S00 misses tell a non-opted-in show's user how to get specials synced."""
    show = _specials_show(sync_specials=sync_specials, season_aliases=season_aliases)

    reason = _missing_episode_reason(show, 0, 1)

    assert "S00E01" in reason
    assert ("enable Specials" in reason) is expect_hint


def test_missing_regular_season_reason_is_unchanged_by_specials_hint():
    """Only season 0 gets the specials hint."""
    show = _specials_show(sync_specials=False, season_aliases=None)

    reason = _missing_episode_reason(show, 3, 1)

    assert "S03E01" in reason
    assert "Specials" not in reason


async def test_season_zero_miss_refreshes_then_matches_for_opted_in_show():
    """An opted-in show's S00 file matches once the refresh brings the special in."""
    file1 = _make_file(filename="Show - Omake Shorts - 01.mkv")
    show = _specials_show(sync_specials=False, season_aliases={"omake shorts": 0})
    refresher = _refresher(added=True)
    special = _episode(ep_id=77, season=0, number=1)

    result, _ = await _run(
        [file1],
        show,
        [_parsed(season=0, episode=1)],
        resolve_results=[None, special],
        refresher=refresher,
    )

    refresher.refresh_episodes.assert_awaited_once_with(show)
    assert result.files_matched == 1
    assert file1.status == FileStatus.MATCHED
    assert file1.episode_id == 77
    assert file1.parsed_season == 0


@pytest.mark.parametrize(("found_season", "accepted"), [(1, False), (3, True)])
async def test_llm_title_match_stays_in_the_parsed_season(found_season, accepted):
    """A title guess from another season must not replace the season the file names."""
    file1 = _make_file(filename="Show.S03E01.mkv")
    show = _make_show()
    show.media_type = "tv"
    session, _ = _recording_parse_session([file1])
    hit = _episode(season=found_season, number=1)

    with (
        patch(f"{_MOD}.parse_filename", AsyncMock(side_effect=[_parsed(season=3, episode=1)])),
        patch(f"{_MOD}.find_show_by_name", AsyncMock(return_value=show)),
        patch(f"{_MOD}.resolve_by_number", AsyncMock(return_value=None)),
        patch(f"{_MOD}.llm_match_episode", AsyncMock(return_value=(hit, found_season, 1))),
        patch(f"{_MOD}.find_duplicate_original", AsyncMock(return_value=None)),
        patch(f"{_MOD}.dismiss_orphans_for_file", AsyncMock()),
    ):
        llm = MagicMock()
        llm.is_available.return_value = True
        await ParseOrchestrator(session, llm=llm).run()

    assert file1.episode_id == (hit.id if accepted else None)
    assert file1.parsed_season == 3


async def test_a_filename_season_tmdb_does_not_list_is_remapped_before_giving_up():
    """A cour-style S02E05 resolves through the episode group map, as in a dry run."""
    file1 = _make_file(filename="Show.S02E05.mkv")
    show = _make_show()
    show.media_type = "tv"
    show.episode_group_map = {"seasons": {}}
    session, _ = _recording_parse_session([file1])
    hit = _episode(season=1, number=17)

    with (
        patch(f"{_MOD}.parse_filename", AsyncMock(side_effect=[_parsed(season=2, episode=5)])),
        patch(f"{_MOD}.find_show_by_name", AsyncMock(return_value=show)),
        patch(
            "jidou.services.episode_file_matching.resolve_with_season",
            AsyncMock(return_value=(hit, 1, 17)),
        ),
        patch(f"{_MOD}.find_duplicate_original", AsyncMock(return_value=None)),
        patch(f"{_MOD}.dismiss_orphans_for_file", AsyncMock()),
    ):
        await ParseOrchestrator(session, llm=None).run()

    assert (file1.episode_id, file1.status) == (hit.id, FileStatus.MATCHED)
