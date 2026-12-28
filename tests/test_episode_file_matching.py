"""Tests for services/episode_file_matching.py — match_entry_to_episode().

Extracted from PathImportOrchestrator._find_episode (see test_path_import.py
for orchestrator-level behavior tests that patch this function as a
collaborator) — these test the matching lookup chain itself in isolation.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from jidou.services.episode_file_matching import match_entry_to_episode
from jidou.services.path_parser import ParsedPathEntry


def _make_episode(*, id: int, show_id: int, season: int, episode: int) -> MagicMock:
    ep = MagicMock()
    ep.id = id
    ep.show_id = show_id
    ep.season_number = season
    ep.episode_number = episode
    ep.absolute_episode_number = None
    ep.file_tracked = False
    return ep


# ---------------------------------------------------------------------------
# LLM filename-parse fallback (unit tests for llm_parse_episode itself live
# in tests/test_episode_match_llm.py)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_uses_llm_when_episode_none() -> None:
    """When regex gives episode=None, the LLM parses the filename and hits the DB."""
    episode = _make_episode(id=10, show_id=1, season=6, episode=11)

    session = AsyncMock()
    ep_result = MagicMock()
    ep_result.scalar_one_or_none.return_value = episode
    session.execute.return_value = ep_result

    mock_response = MagicMock()
    mock_response.content = '{"season": 6, "episode": 11}'
    llm = MagicMock()
    llm.is_available.return_value = True
    llm.complete = AsyncMock(return_value=mock_response)

    entry = ParsedPathEntry(
        raw_path=r"Z:\tv\Criminal Minds\Season 6\Episode 11 - 25 to Life.avi",
        show_dir="Criminal Minds",
        show_root=r"Z:\tv\Criminal Minds",
        season=6,
        episode=None,  # regex could not parse
        is_absolute=False,
    )

    ep, season, ep_num = await match_entry_to_episode(
        session, llm, show_id=1, show_title="Criminal Minds", entry=entry
    )
    assert ep is episode
    assert season == 6
    assert ep_num == 11
    llm.complete.assert_called_once()


@pytest.mark.asyncio
async def test_returns_none_when_llm_also_fails() -> None:
    """If episode is None and both the LLM parse and the title-list fallback
    fail, no episode is matched."""
    session = AsyncMock()
    llm = MagicMock()
    llm.is_available.return_value = True
    llm.complete = AsyncMock(return_value=MagicMock(content='{"season": null, "episode": null}'))

    entry = ParsedPathEntry(
        raw_path=r"Z:\tv\SomeShow\Season 1\SomeShow.Extras.mkv",
        show_dir="SomeShow",
        show_root=r"Z:\tv\SomeShow",
        season=1,
        episode=None,
        is_absolute=False,
    )

    with patch(
        "jidou.services.episode_file_matching.llm_match_episode",
        AsyncMock(return_value=(None, None, None)),
    ) as mock_llm_match:
        ep, season, ep_num = await match_entry_to_episode(
            session, llm, show_id=1, show_title="SomeShow", entry=entry
        )
    assert ep is None
    assert season == 1
    assert ep_num is None
    mock_llm_match.assert_called_once()


@pytest.mark.asyncio
async def test_matches_via_title_when_no_number_anywhere() -> None:
    """A filename with no season/episode number anywhere still gets a shot at
    matching by title against the show's full episode list (issue #312): when
    llm_parse_episode also can't extract a number, the title-list match is
    tried as a last resort instead of giving up immediately.
    """
    episode = _make_episode(id=42, show_id=1, season=3, episode=5)

    llm = MagicMock()
    llm.is_available.return_value = True
    llm.complete = AsyncMock(return_value=MagicMock(content='{"season": null, "episode": null}'))

    entry = ParsedPathEntry(
        raw_path=r"Z:\tv\Show\The Series Finale.mkv",
        show_dir="Show",
        show_root=r"Z:\tv\Show",
        season=None,
        episode=None,
        is_absolute=True,
    )

    with patch(
        "jidou.services.episode_file_matching.llm_match_episode",
        AsyncMock(return_value=(episode, 3, 5)),
    ) as mock_llm_match:
        ep, season, ep_num = await match_entry_to_episode(
            AsyncMock(), llm, show_id=1, show_title="Show", entry=entry
        )

    assert ep is episode
    assert season == 3
    assert ep_num == 5
    mock_llm_match.assert_called_once()


# ---------------------------------------------------------------------------
# Additional lookup branches
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_season_gt_1_miss_tries_absolute_lookup_then_llm() -> None:
    """A season>1 S/E miss tries absolute-number lookups before the LLM."""
    session = AsyncMock()
    miss = MagicMock()
    miss.scalar_one_or_none.return_value = None
    session.execute = AsyncMock(return_value=miss)

    entry = ParsedPathEntry(
        raw_path=r"Z:\tv\Show\Season 3\Show.S03E99.mkv",
        show_dir="Show",
        show_root=r"Z:\tv\Show",
        season=3,
        episode=99,
        is_absolute=False,
    )

    with patch(
        "jidou.services.episode_file_matching.llm_match_episode",
        AsyncMock(return_value=(None, None, None)),
    ) as mock_llm_match:
        ep, season, ep_num = await match_entry_to_episode(
            session, AsyncMock(), show_id=1, show_title="Show", entry=entry
        )

    assert ep is None
    assert season == 3
    assert ep_num == 99
    mock_llm_match.assert_called_once()
    # S/E lookup + absolute_episode_number lookup + season-1 fallback lookup = 3.
    # (No episode_group_map was passed, so the declared-season remap step is a
    # free no-op that issues no query of its own.)
    assert session.execute.call_count == 3


@pytest.mark.asyncio
async def test_season_gt_1_miss_resolves_via_absolute_lookup() -> None:
    """A season>1 S/E miss that resolves via absolute lookup never reaches the LLM."""
    matched_episode = _make_episode(id=9, show_id=1, season=3, episode=99)

    miss = MagicMock()
    miss.scalar_one_or_none.return_value = None
    hit = MagicMock()
    hit.scalar_one_or_none.return_value = matched_episode

    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[miss, hit])

    entry = ParsedPathEntry(
        raw_path=r"Z:\tv\Show\Season 3\Show.S03E99.mkv",
        show_dir="Show",
        show_root=r"Z:\tv\Show",
        season=3,
        episode=99,
        is_absolute=False,
    )

    with patch(
        "jidou.services.episode_file_matching.llm_match_episode",
        AsyncMock(return_value=(None, None, None)),
    ) as mock_llm:
        ep, season, ep_num = await match_entry_to_episode(
            session, AsyncMock(), show_id=1, show_title="Show", entry=entry
        )

    assert ep is matched_episode
    assert season == 3
    assert ep_num == 99
    mock_llm.assert_not_called()
    assert session.execute.call_count == 2


@pytest.mark.asyncio
async def test_season_gt_1_miss_uses_absolute_candidate_over_bare_episode() -> None:
    """An ambiguous compact-code guess (e.g. "212" -> S02E12) uses the raw
    joined number for the absolute lookup, not the split episode component —
    this is exactly the "One Piece 212" / "Bleach 260" scenario.
    """
    matched_episode = _make_episode(id=9, show_id=1, season=1, episode=212)

    miss = MagicMock()
    miss.scalar_one_or_none.return_value = None
    hit = MagicMock()
    hit.scalar_one_or_none.return_value = matched_episode

    bound_absolute_numbers: list[int] = []

    async def capture_execute(stmt: object) -> MagicMock:
        params = stmt.compile().params  # type: ignore[attr-defined]
        if "absolute_episode_number_1" in params:
            bound_absolute_numbers.append(params["absolute_episode_number_1"])
            return hit
        return miss

    session = AsyncMock()
    session.execute = AsyncMock(side_effect=capture_execute)

    # Compact-code guessed S02E12 from "212", but absolute_candidate=212 is
    # the raw number — that's what must be used for the absolute lookup.
    entry = ParsedPathEntry(
        raw_path=r"Z:\anime tv\One Piece\One Piece 212.mkv",
        show_dir="One Piece",
        show_root=r"Z:\anime tv\One Piece",
        season=2,
        episode=12,
        is_absolute=False,
        absolute_candidate=212,
    )

    with patch(
        "jidou.services.episode_file_matching.llm_match_episode",
        AsyncMock(return_value=(None, None, None)),
    ) as mock_llm:
        ep, _season, _ep_num = await match_entry_to_episode(
            session, AsyncMock(), show_id=1, show_title="One Piece", entry=entry
        )

    assert ep is matched_episode
    mock_llm.assert_not_called()
    assert bound_absolute_numbers == [212]


@pytest.mark.asyncio
async def test_absolute_number_column_hit() -> None:
    """No season known; absolute_episode_number column match is used directly."""
    episode = _make_episode(id=5, show_id=1, season=1, episode=146)
    episode.absolute_episode_number = 146

    session = AsyncMock()
    abs_hit = MagicMock()
    abs_hit.scalar_one_or_none.return_value = episode
    session.execute = AsyncMock(return_value=abs_hit)

    entry = ParsedPathEntry(
        raw_path=r"Z:\anime tv\HxH\HxH - 146.mkv",
        show_dir="HxH",
        show_root=r"Z:\anime tv\HxH",
        season=None,
        episode=146,
        is_absolute=True,
    )

    ep, season, ep_num = await match_entry_to_episode(
        session, AsyncMock(), show_id=1, show_title="HxH", entry=entry
    )
    assert ep is episode
    assert season is None
    assert ep_num == 146
    assert session.execute.call_count == 1


@pytest.mark.asyncio
async def test_falls_through_to_llm_match_when_all_lookups_fail() -> None:
    """When the absolute-number and Season-1 fallback lookups both miss, falls back to the LLM."""
    session = AsyncMock()
    miss = MagicMock()
    miss.scalar_one_or_none.return_value = None
    session.execute = AsyncMock(return_value=miss)

    entry = ParsedPathEntry(
        raw_path=r"Z:\anime tv\HxH\HxH - 999.mkv",
        show_dir="HxH",
        show_root=r"Z:\anime tv\HxH",
        season=None,
        episode=999,
        is_absolute=True,
    )

    with patch(
        "jidou.services.episode_file_matching.llm_match_episode",
        AsyncMock(return_value=(None, None, None)),
    ) as mock_llm_match:
        ep, season, ep_num = await match_entry_to_episode(
            session, AsyncMock(), show_id=1, show_title="HxH", entry=entry
        )

    assert ep is None
    assert season is None
    assert ep_num == 999
    mock_llm_match.assert_called_once()
    # absolute_episode_number lookup + Season-1 fallback lookup = 2 execute
    # calls before giving up.
    assert session.execute.call_count == 2


@pytest.mark.asyncio
async def test_season_gt_1_miss_resolves_via_episode_group_remap() -> None:
    """A season>1 S/E miss resolves through episode_group_map before absolute/LLM.

    This is the Frieren regression case: a fansub's "Season 02" folder (S2E01)
    doesn't exist in TMDB's real single-season structure, but the show's
    type-6 episode_group_map says declared season 2 position 1 is really
    (season=1, episode=4) -- the remap must resolve it without ever falling
    through to the absolute-number column or the LLM.
    """
    from jidou.services.episode_group_mapping import to_storage_map

    remapped_episode = _make_episode(id=9, show_id=1, season=1, episode=4)

    miss = MagicMock()
    miss.scalar_one_or_none.return_value = None
    hit = MagicMock()
    hit.scalar_one_or_none.return_value = remapped_episode

    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[miss, hit])

    episode_group_map = to_storage_map({6: {1: [(1, 1), (1, 2), (1, 3)], 2: [(1, 4), (1, 5)]}})

    entry = ParsedPathEntry(
        raw_path=r"Z:\anime tv\Frieren\Season 02\Frieren.S02E01.mkv",
        show_dir="Frieren",
        show_root=r"Z:\anime tv\Frieren",
        season=2,
        episode=1,
        is_absolute=False,
    )

    with patch(
        "jidou.services.episode_file_matching.llm_match_episode",
        AsyncMock(return_value=(None, None, None)),
    ) as mock_llm:
        ep, season, ep_num = await match_entry_to_episode(
            session,
            AsyncMock(),
            show_id=1,
            show_title="Frieren",
            entry=entry,
            episode_group_map=episode_group_map,
        )

    assert ep is remapped_episode
    assert season == 1
    assert ep_num == 4
    mock_llm.assert_not_called()
    assert session.execute.call_count == 2


@pytest.mark.asyncio
async def test_season_gt_1_miss_remap_miss_falls_through_to_absolute() -> None:
    """When the remapped (season, episode) pair also misses the DB, falls through
    to the absolute-number lookup rather than giving up immediately."""
    from jidou.services.episode_group_mapping import to_storage_map

    session = AsyncMock()
    miss = MagicMock()
    miss.scalar_one_or_none.return_value = None
    session.execute = AsyncMock(return_value=miss)

    episode_group_map = to_storage_map({6: {1: [(1, 1), (1, 2), (1, 3)], 2: [(1, 4), (1, 5)]}})

    entry = ParsedPathEntry(
        raw_path=r"Z:\anime tv\Frieren\Season 02\Frieren.S02E01.mkv",
        show_dir="Frieren",
        show_root=r"Z:\anime tv\Frieren",
        season=2,
        episode=1,
        is_absolute=False,
    )

    with patch(
        "jidou.services.episode_file_matching.llm_match_episode",
        AsyncMock(return_value=(None, None, None)),
    ) as mock_llm:
        ep, _season, _ep_num = await match_entry_to_episode(
            session,
            AsyncMock(),
            show_id=1,
            show_title="Frieren",
            entry=entry,
            episode_group_map=episode_group_map,
        )

    assert ep is None
    mock_llm.assert_called_once()
    # S/E miss + remapped S/E miss + absolute lookup + Season-1 fallback = 4.
    assert session.execute.call_count == 4


@pytest.mark.asyncio
async def test_llm_fills_in_season_when_originally_none() -> None:
    """When both season and episode are unknown, the LLM's season is adopted too."""
    episode = _make_episode(id=8, show_id=1, season=4, episode=12)

    mock_response = MagicMock()
    mock_response.content = '{"season": 4, "episode": 12}'
    llm = MagicMock()
    llm.is_available.return_value = True
    llm.complete = AsyncMock(return_value=mock_response)

    session = AsyncMock()
    hit = MagicMock()
    hit.scalar_one_or_none.return_value = episode
    session.execute = AsyncMock(return_value=hit)

    entry = ParsedPathEntry(
        raw_path=r"Z:\tv\Show\some_unusual_filename.mkv",
        show_dir="Show",
        show_root=r"Z:\tv\Show",
        season=None,  # regex could not determine season
        episode=None,  # regex could not determine episode either
        is_absolute=True,
    )

    ep, season, ep_num = await match_entry_to_episode(
        session, llm, show_id=1, show_title="Show", entry=entry
    )
    assert ep is episode
    assert season == 4
    assert ep_num == 12
    # Confirms the S/E lookup ran with the LLM-supplied season (4), not a miss.
    assert session.execute.call_count == 1


# ---------------------------------------------------------------------------
# LLM fallback diagnostics — outcomes reflected in the returned season/episode
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_surfaces_llm_season_when_episode_still_none() -> None:
    """Bugbot-caught regression: llm_parse_episode can resolve a season
    without an episode. That season must not be silently discarded just
    because the title-list fallback also fails.
    """
    mock_response = MagicMock()
    mock_response.content = '{"season": 2, "episode": null}'
    llm = MagicMock()
    llm.is_available.return_value = True
    llm.complete = AsyncMock(return_value=mock_response)

    entry = ParsedPathEntry(
        raw_path=r"Z:\tv\Show\Show Extras.mkv",
        show_dir="Show",
        show_root=r"Z:\tv\Show",
        season=None,  # regex found no season either
        episode=None,
        is_absolute=True,
    )

    with patch(
        "jidou.services.episode_file_matching.llm_match_episode",
        AsyncMock(return_value=(None, None, None)),
    ):
        ep, season, episode_num = await match_entry_to_episode(
            AsyncMock(), llm, show_id=1, show_title="Show", entry=entry
        )

    assert ep is None
    assert season == 2  # LLM's season must be surfaced, not discarded
    assert episode_num is None


@pytest.mark.asyncio
async def test_uses_llm_match_season_episode_over_stale_locals() -> None:
    """Bugbot-caught regression: when llm_match_episode proposes a season/episode
    that has no matching DB row, the result must reflect what llm_match_episode
    actually proposed, not the season/episode from before it ran, so the
    "No match" event agrees with the separate "LLM episode-list match proposed
    ..." warn event emitted by the caller.
    """
    session = AsyncMock()
    miss = MagicMock()
    miss.scalar_one_or_none.return_value = None
    session.execute = AsyncMock(return_value=miss)

    entry = ParsedPathEntry(
        raw_path=r"Z:\tv\Show\Season 3\Show.S03E99.mkv",
        show_dir="Show",
        show_root=r"Z:\tv\Show",
        season=3,
        episode=99,
        is_absolute=False,
    )

    # llm_match_episode proposed S05E10, distinct from the pre-existing S03E99.
    with patch(
        "jidou.services.episode_file_matching.llm_match_episode",
        AsyncMock(return_value=(None, 5, 10)),
    ):
        ep, season, episode_num = await match_entry_to_episode(
            session, AsyncMock(), show_id=1, show_title="Show", entry=entry
        )

    assert ep is None
    assert season == 5
    assert episode_num == 10


@pytest.mark.asyncio
async def test_match_entry_no_episode_uses_llm_season_when_list_match_has_none() -> None:
    """With no regex episode, the LLM's season survives an episode-list match that has none."""
    entry = ParsedPathEntry(
        raw_path=r"Z:\tv\Show\Extras.mkv",
        show_dir="Show",
        show_root=r"Z:\tv\Show",
        season=None,
        episode=None,
        is_absolute=True,
    )

    with (
        patch(
            "jidou.services.episode_file_matching.llm_parse_episode",
            AsyncMock(return_value=(3, None)),
        ),
        patch(
            "jidou.services.episode_file_matching.llm_match_episode",
            AsyncMock(return_value=(None, None, None)),
        ),
    ):
        result = await match_entry_to_episode(
            AsyncMock(), MagicMock(), show_id=1, show_title="Show", entry=entry
        )

    assert result == (None, 3, None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("llm_result", "defaults", "expected"),
    [
        ((None, None, None), (4, 9), (None, 4, 9)),
        ((None, 2, None), (4, 9), (None, 2, 9)),
        ((None, None, 5), (4, 9), (None, 4, 5)),
        ((None, 2, 5), (None, None), (None, 2, 5)),
        ((None, None, None), (None, None), (None, None, None)),
    ],
)
async def test_llm_list_fallback_fills_only_missing_halves_with_defaults(
    llm_result: tuple[None, int | None, int | None],
    defaults: tuple[int | None, int | None],
    expected: tuple[None, int | None, int | None],
) -> None:
    """Whichever half the LLM leaves empty falls back to the caller's default."""
    from jidou.services.episode_file_matching import _llm_list_fallback

    with patch(
        "jidou.services.episode_file_matching.llm_match_episode",
        AsyncMock(return_value=llm_result),
    ):
        result = await _llm_list_fallback(
            AsyncMock(),
            MagicMock(),
            1,
            "Show",
            "f.mkv",
            default_season=defaults[0],
            default_episode=defaults[1],
            on_event=None,
        )

    assert result == expected


# ---------------------------------------------------------------------------
# A declared season is never silently crossed
# ---------------------------------------------------------------------------


def _entry(
    season: int | None,
    episode: int | None,
    *,
    absolute_candidate: int | None = None,
    season_from_folder: bool = False,
) -> ParsedPathEntry:
    return ParsedPathEntry(
        raw_path="/tv/Show/file.mkv",
        show_dir="Show",
        show_root="/tv/Show",
        season=season,
        episode=episode,
        is_absolute=season is None,
        absolute_candidate=absolute_candidate,
        season_from_folder=season_from_folder,
    )


async def _match_with_hits(
    entry: ParsedPathEntry,
    *,
    absolute: MagicMock | None = None,
    llm_hit: MagicMock | None = None,
) -> MagicMock | None:
    """Match *entry* with the season lookup missing and the fallbacks scripted."""

    async def _resolve(_session: object, _show: int, season: int | None, _ep: int) -> object:
        return absolute if season is None else None

    number = None if llm_hit is None else llm_hit.season_number
    module = "jidou.services.episode_file_matching"
    with (
        patch(f"{module}.resolve_episode", _resolve),
        patch(f"{module}.llm_parse_episode", AsyncMock(return_value=(None, None))),
        patch(f"{module}.llm_match_episode", AsyncMock(return_value=(llm_hit, number, 5))),
    ):
        ep, _, _ = await match_entry_to_episode(AsyncMock(), None, 1, "Show", entry)
    return ep


@pytest.mark.asyncio
@pytest.mark.parametrize("fallback", ["absolute", "llm_hit"])
@pytest.mark.parametrize(
    ("declared", "found", "accepted"), [(3, 1, False), (3, 3, True), (1, 2, True), (0, 1, False)]
)
async def test_a_fallback_hit_stays_in_the_declared_season(
    fallback: str, declared: int, found: int, accepted: bool
) -> None:
    hit = _make_episode(id=9, show_id=1, season=found, episode=5)

    ep = await _match_with_hits(_entry(declared, 5, season_from_folder=True), **{fallback: hit})

    assert ep is (hit if accepted else None)


@pytest.mark.asyncio
async def test_a_title_match_stays_in_the_folder_season() -> None:
    hit = _make_episode(id=9, show_id=1, season=1, episode=5)

    assert await _match_with_hits(_entry(3, None, season_from_folder=True), llm_hit=hit) is None


@pytest.mark.asyncio
async def test_a_season_guessed_from_a_compact_code_declares_nothing() -> None:
    hit = _make_episode(id=9, show_id=1, season=9, episode=4)

    ep = await _match_with_hits(_entry(2, 12, absolute_candidate=212), absolute=hit)

    assert ep is hit


@pytest.mark.asyncio
async def test_a_rejected_hit_is_reported() -> None:
    hit = _make_episode(id=9, show_id=1, season=1, episode=5)
    events: list[str] = []

    async def _event(_level: str, message: str, _ctx: object = None) -> None:
        events.append(message)

    module = "jidou.services.episode_file_matching"
    with (
        patch(f"{module}.resolve_episode", AsyncMock(return_value=None)),
        patch(f"{module}.llm_match_episode", AsyncMock(return_value=(hit, 1, 5))),
    ):
        await match_entry_to_episode(
            AsyncMock(), None, 1, "Show", _entry(3, 5, season_from_folder=True), on_event=_event
        )

    assert events == ["Ignored S01E05 for 'file.mkv': the file says season 3"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("filename_season", "accepted"), [(2, False), (1, True), (None, True)])
async def test_a_filename_stating_a_later_season_skips_the_absolute_number(
    filename_season: int | None, accepted: bool
) -> None:
    season = filename_season or 2
    hit = _make_episode(id=9, show_id=1, season=season, episode=2)
    entry = _entry(season, 14, season_from_folder=True)
    entry.filename_season = filename_season

    ep = await _match_with_hits(entry, absolute=hit)

    assert ep is (hit if accepted else None)
