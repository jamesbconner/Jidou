"""ParseOrchestrator falls back to the folder a file arrived in.

When the filename names no show (blank, or a junk name that resolves to nothing),
the file's own folder below the scan root is tried through the exact
(non-fuzzy) show lookup. A filename that resolves is never overridden.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from jidou.models.downloaded_file import FileStatus
from jidou.orchestrators.parse_orchestrator import ParseOrchestrator
from jidou.services.filename_parser import FilenameParseResult
from tests.test_orchestrators.test_match_orchestrator import (
    _llm,
    _make_file,
    _make_show,
    _parsed,
    _recording_parse_session,
)

_MOD = "jidou.orchestrators.parse_orchestrator"
_ROOT = "/data/incoming"
_PATH = f"{_ROOT}/Show Name/Season 2/05.mkv"


def _file(path: str = _PATH) -> MagicMock:
    f = _make_file(filename=path.rsplit("/", 1)[1])
    f.remote_path = path
    return f


def _show(title: str = "Show Name", show_id: int = 10) -> MagicMock:
    show = _make_show(show_id=show_id, title=title)
    show.media_type = "tv"
    return show


def _lookup(by_name: dict[str, MagicMock]) -> AsyncMock:
    async def find(session, name, *, fuzzy=False):
        return by_name.get(name)

    return AsyncMock(side_effect=find)


async def _run(
    file: MagicMock,
    parsed: FilenameParseResult,
    shows: dict[str, MagicMock],
    *,
    roots: tuple[str, ...] = (_ROOT,),
    llm: MagicMock | None = None,
    dry_run: bool = False,
    episode_exists: bool = True,
):
    session, _ = _recording_parse_session([file])
    find = _lookup(shows)
    resolve = AsyncMock(
        return_value=MagicMock(id=99, season_number=2, episode_number=5) if episode_exists else None
    )
    events: list[tuple[str, str]] = []

    async def on_event(level: str, message: str, ctx: dict) -> None:
        events.append((level, message))

    with (
        patch(f"{_MOD}.parse_filename", AsyncMock(return_value=parsed)),
        patch(f"{_MOD}.find_show_by_name", find),
        patch(f"{_MOD}.find_show_by_exact_name", find),
        patch("jidou.services.episode_file_matching.resolve_episode", resolve),
        patch(f"{_MOD}.llm_match_episode", AsyncMock(return_value=(None, None, None))),
        patch(f"{_MOD}.find_duplicate_original", AsyncMock(return_value=None)),
        patch(f"{_MOD}.dismiss_orphans_for_file", AsyncMock()),
    ):
        orch = ParseOrchestrator(session, llm=llm, remote_roots=roots)
        result = await orch.run(dry_run=dry_run, on_event=on_event)
    return result, find, resolve, events


async def test_blank_name_is_matched_by_the_folder() -> None:
    file, show = _file(), _show()

    result, find, _, events = await _run(
        file, _parsed(show_name=None, season=None), {"Show Name": show}
    )

    assert result.files_matched == 1
    assert file.status == FileStatus.MATCHED
    assert file.show_id == show.id
    folder_call = find.await_args_list[-1]
    assert folder_call.args[1] == "Show Name"
    assert folder_call.kwargs == {}  # the exact lookup has no fuzzy option
    assert any("by folder 'Show Name'" in message for _, message in events)


async def test_junk_non_blank_name_also_falls_back() -> None:
    file, show = _file(), _show()

    result, _, _, _ = await _run(
        file, _parsed(show_name="Episode", season=None), {"Show Name": show}
    )

    assert result.files_matched == 1
    assert file.show_id == show.id


async def test_a_filename_that_resolves_is_never_overridden() -> None:
    file = _file()
    show_a, show_b = _show("Show A", 1), _show("Show Name", 2)

    result, find, _, _ = await _run(
        file, _parsed(show_name="Show A"), {"Show A": show_a, "Show Name": show_b}
    )

    assert file.show_id == show_a.id
    assert [c.args[1] for c in find.await_args_list] == ["Show A"]
    assert result.files_matched == 1


async def test_folder_lookup_is_never_fuzzy() -> None:
    _, find, _, _ = await _run(_file(), _parsed(show_name=None), {})

    assert [c.args[1] for c in find.await_args_list] == ["Show Name"]
    assert all("fuzzy" not in c.kwargs for c in find.await_args_list)


async def test_unknown_folder_stays_unmatched() -> None:
    file = _file()

    result, _, _, _ = await _run(file, _parsed(show_name=None), {})

    assert result.files_matched == 0
    assert file.status == FileStatus.UNMATCHED
    assert file.error_message == "LLM could not identify a show name"


async def test_the_root_folder_itself_is_never_tried() -> None:
    file = _file(f"{_ROOT}/05.mkv")

    _, find, _, _ = await _run(file, _parsed(show_name=None), {"incoming": _show("incoming")})

    assert find.await_count == 0
    assert file.status == FileStatus.UNMATCHED


async def test_no_roots_means_no_folder_lookup() -> None:
    file = _file()

    _, find, _, _ = await _run(file, _parsed(show_name=None), {"Show Name": _show()}, roots=())

    assert find.await_count == 0
    assert file.status == FileStatus.UNMATCHED


async def test_missing_season_comes_from_the_season_folder() -> None:
    file = _file()

    _, _, resolve, _ = await _run(
        file, _parsed(show_name=None, season=None, episode=5), {"Show Name": _show()}
    )

    assert resolve.await_args.args[2:] == (2, 5)


async def test_a_parsed_season_beats_the_folder_season() -> None:
    file = _file()

    _, _, resolve, _ = await _run(
        file, _parsed(show_name=None, season=3, episode=5), {"Show Name": _show()}
    )

    assert resolve.await_args.args[2:] == (3, 5)


async def test_no_alias_is_written_for_a_folder_match() -> None:
    file, show = _file(), _show()

    with patch(f"{_MOD}.add_alias") as add_alias:
        await _run(file, _parsed(show_name="Episode", season=None), {"Show Name": show})

    add_alias.assert_not_called()
    assert show.aliases == []


async def test_a_low_confidence_result_is_flagged_not_folder_matched() -> None:
    file = _file()

    result, find, _, _ = await _run(
        file,
        _parsed(show_name=None, confidence=0.3),
        {"Show Name": _show()},
        llm=_llm(),
    )

    assert result.files_matched == 0
    assert find.await_count == 0
    assert file.status == FileStatus.UNMATCHED


async def test_dry_run_reports_the_folder_match_without_touching_the_file() -> None:
    file = _file()

    result, _, _, events = await _run(
        file, _parsed(show_name=None, season=None, episode=5), {"Show Name": _show()}, dry_run=True
    )

    assert result.files_matched == 1
    assert file.show_id is None
    assert file.status == FileStatus.DOWNLOADED
    assert any("Would match" in message for _, message in events)


async def test_only_the_parent_folder_is_tried_never_the_ones_above() -> None:
    file = _file(f"{_ROOT}/Example Show/Example Show - New Arc/05.mkv")
    show = _show("Example Show")

    result, find, _, _ = await _run(
        file, _parsed(show_name=None, season=None), {"Example Show": show}
    )

    assert [c.args[1] for c in find.await_args_list] == ["Example Show - New Arc"]
    assert result.files_matched == 0
    assert file.show_id is None
    assert file.status == FileStatus.UNMATCHED


async def test_a_root_of_slash_does_not_walk_up_the_drive() -> None:
    file = _file("/home/media/Show Name/05.mkv")

    _, find, _, _ = await _run(file, _parsed(show_name=None), {"home": _show("home")}, roots=("/",))

    assert [c.args[1] for c in find.await_args_list] == ["Show Name"]


async def test_a_file_directly_in_a_slash_root_is_not_looked_up() -> None:
    file = _file("/05.mkv")

    _, find, _, _ = await _run(file, _parsed(show_name=None), {}, roots=("/",))

    assert find.await_count == 0


async def test_the_folder_season_is_kept_on_the_file_when_the_episode_is_missing() -> None:
    file = _file(f"{_ROOT}/Show Name/Season 3/05.mkv")

    result, _, _, _ = await _run(
        file,
        _parsed(show_name=None, season=None, episode=5),
        {"Show Name": _show()},
        episode_exists=False,
    )

    assert result.files_matched == 0
    assert file.show_id == 10
    assert file.parsed_season == 3


# ---------------------------------------------------------------------------
# The season folder also counts when the filename itself names the show
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("show_name", "parsed_season", "aliases", "expected"),
    [
        ("Show Name", None, None, 2),  # the folder
        ("Show Name", 3, None, 3),  # the filename beats the folder
        ("Show Name - Arc", None, {"arc": 4}, 4),  # a season name beats the folder
        ("Show Name - Unmapped Arc", None, None, 2),  # the folder settles an unknown arc
    ],
)
async def test_season_precedence_is_filename_then_season_name_then_folder(
    show_name: str,
    parsed_season: int | None,
    aliases: dict[str, int] | None,
    expected: int,
) -> None:
    file, show = _file(), _show()
    show.season_aliases = aliases

    _, _, resolve, _ = await _run(
        file, _parsed(show_name=show_name, season=parsed_season, episode=5), {show_name: show}
    )

    assert resolve.await_args_list[0].args[2:] == (expected, 5)


async def test_dry_run_reads_the_season_folder_too() -> None:
    file = _file()

    _, _, resolve, _ = await _run(
        file,
        _parsed(show_name="Show Name", season=None, episode=5),
        {"Show Name": _show()},
        dry_run=True,
    )

    assert resolve.await_args_list[0].args[2:] == (2, 5)
    assert file.parsed_season != 2


async def test_a_movie_ignores_the_season_folder() -> None:
    file, show = _file(), _show()
    show.media_type = "movie"

    await _run(
        file,
        _parsed(show_name="Show Name", season=None, episode=None),
        {"Show Name": show},
        episode_exists=False,
    )

    assert file.parsed_season is None
