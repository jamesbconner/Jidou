"""Media filesystem access is confined to the configured library and staging folders."""

import os
import threading
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from jidou.api.routes import show_episodes, show_local_files
from jidou.api.routes.files import verify_paths
from jidou.config import settings
from jidou.models.downloaded_file import FileStatus
from jidou.orchestrators.route_orchestrator import (
    RouteOrchestrator,
    RouteOutcome,
    unique_destination,
)
from jidou.schemas.file_schema import FileMatchRequest, VerifyPathsRequest
from jidou.schemas.show_schema import LinkFileRequest, LinkMovieFileRequest, ShowCreate, ShowPaths
from jidou.services.file_reconciliation import reconcile_local_file_existence
from jidou.services.media_boundary import MediaBoundary
from jidou.services.path_containment import is_within_directory
from jidou.services.path_parser import scan_show_directory


def _link_dir(link: Path, target: Path) -> None:
    """Create a directory symlink, or a junction where symlinks need privileges."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        import _winapi

        _winapi.CreateJunction(str(target), str(link))


@pytest.fixture
def folders(tmp_path: Path) -> dict[str, Path]:
    """Three libraries, a staging folder and one folder outside all of them."""
    result = {n: tmp_path / n for n in ("tv", "anime", "movies", "staging", "outside")}
    for folder in result.values():
        folder.mkdir()
        (folder / "ep.mkv").write_bytes(b"x")
    return result


@pytest.fixture
def boundary(folders: dict[str, Path]) -> MediaBoundary:
    return MediaBoundary(
        library_roots=(str(folders["tv"]), str(folders["anime"]), str(folders["movies"])),
        staging_root=str(folders["staging"]),
    )


@pytest.fixture
def configured(folders: dict[str, Path]):
    """Point the application settings at the temporary folders."""
    with patch.multiple(
        settings,
        local_tv_path=str(folders["tv"]),
        local_anime_path=str(folders["anime"]),
        local_movie_path=str(folders["movies"]),
        local_staging_path=str(folders["staging"]),
    ):
        yield


@pytest.mark.parametrize("name", ["tv", "anime", "movies"])
def test_library_folders_are_inside(
    boundary: MediaBoundary, folders: dict[str, Path], name: str
) -> None:
    assert boundary.in_library(str(folders[name] / "ep.mkv"))
    assert boundary.in_media(str(folders[name] / "ep.mkv"))


def test_staging_is_media_but_not_a_library(
    boundary: MediaBoundary, folders: dict[str, Path]
) -> None:
    path = str(folders["staging"] / "ep.mkv")
    assert boundary.in_media(path)
    assert not boundary.in_library(path)


@pytest.mark.parametrize("suffix", ["", "/../outside/ep.mkv"])
def test_outside_paths_are_rejected(
    boundary: MediaBoundary, folders: dict[str, Path], suffix: str
) -> None:
    path = str(folders["tv"]) + suffix if suffix else str(folders["outside"])
    assert not boundary.in_library(path)
    assert not boundary.in_media(path)


def test_filesystem_root_is_rejected(boundary: MediaBoundary, folders: dict[str, Path]) -> None:
    assert not boundary.in_library(folders["tv"].anchor)


def test_blank_root_allows_nothing() -> None:
    assert not MediaBoundary(library_roots=("",), staging_root="").in_media(str(Path.cwd()))


def test_embedded_nul_is_rejected(tmp_path: Path) -> None:
    assert not is_within_directory(f"{tmp_path}/a\x00", str(tmp_path))


def test_scan_skips_links_that_leave_the_libraries(
    boundary: MediaBoundary, folders: dict[str, Path]
) -> None:
    show = folders["tv"] / "Show"
    show.mkdir()
    (show / "keep.mkv").write_bytes(b"x")
    _link_dir(show / "Season 9", folders["outside"])

    entries = scan_show_directory(str(show), is_allowed=boundary.in_library_path)

    assert [Path(e.raw_path).name for e in entries] == ["keep.mkv"]


def test_scan_of_a_folder_outside_the_libraries_returns_nothing(
    boundary: MediaBoundary, folders: dict[str, Path]
) -> None:
    assert scan_show_directory(str(folders["outside"]), is_allowed=boundary.in_library_path) == []


@pytest.mark.asyncio
async def test_verify_paths_reports_outside_files_as_absent(
    folders: dict[str, Path], configured: None
) -> None:
    inside, staged, outside = (str(folders[n] / "ep.mkv") for n in ("tv", "staging", "outside"))

    result = await verify_paths(VerifyPathsRequest(paths=[inside, staged, outside]))

    assert result.existing == [inside, staged]


@pytest.mark.parametrize(
    "build",
    [
        lambda p: ShowPaths(local_path=p),
        lambda p: ShowCreate(title="T", tmdb_id=1, media_type="tv", local_path=p),
        lambda p: FileMatchRequest(tmdb_id=1, local_path=p),
    ],
)
def test_requests_reject_a_local_path_outside_the_libraries(
    build, folders: dict[str, Path], configured: None
) -> None:
    assert build(str(folders["tv"] / "Show")).local_path
    assert build(None).local_path is None
    for bad in (str(folders["outside"]), str(folders["staging"]), folders["tv"].anchor):
        with pytest.raises(ValidationError, match="configured library folder"):
            build(bad)


def _show(local_path: Path, **kwargs: object) -> MagicMock:
    return MagicMock(
        id=1, local_path=str(local_path), title="Show", content_type="tv", media_type="tv", **kwargs
    )


def _session() -> AsyncMock:
    session = AsyncMock()
    session.execute.return_value = MagicMock()
    return session


@pytest.mark.asyncio
@pytest.mark.parametrize("movie", [False, True])
async def test_scan_endpoints_refuse_a_show_folder_outside_the_libraries(
    folders: dict[str, Path], configured: None, movie: bool
) -> None:
    show = _show(folders["outside"])
    show.content_type = "movie" if movie else "tv"
    with (
        patch.object(show_local_files, "get_show_or_404", AsyncMock(return_value=show)),
        pytest.raises(HTTPException) as err,
    ):
        if movie:
            await show_local_files.scan_show_local_movie_file(
                1, replace=False, db_session=_session()
            )
        else:
            await show_local_files.scan_show_local_files(1, db_session=_session(), llm=None)

    assert err.value.status_code == 422
    assert "configured library folders" in err.value.detail


@pytest.mark.asyncio
async def test_link_movie_refuses_a_show_folder_outside_the_libraries(
    folders: dict[str, Path], configured: None
) -> None:
    show = _show(folders["outside"])
    show.content_type = "movie"
    payload = LinkMovieFileRequest(path=str(folders["outside"] / "ep.mkv"))
    with (
        patch.object(show_local_files, "get_show_or_404", AsyncMock(return_value=show)),
        pytest.raises(HTTPException, match="configured library folders"),
    ):
        await show_local_files.link_movie_file(1, payload, db_session=_session())


@pytest.mark.asyncio
async def test_link_episode_refuses_a_show_folder_outside_the_libraries(
    folders: dict[str, Path], configured: None
) -> None:
    payload = LinkFileRequest(path=str(folders["outside"] / "ep.mkv"))
    show = _show(folders["outside"])
    with (
        patch.object(show_episodes, "get_show_or_404", AsyncMock(return_value=show)),
        pytest.raises(HTTPException, match="configured library folders"),
    ):
        await show_episodes.link_episode_file(1, 2, payload, db_session=_session())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("show_folder", "source_folder", "reason"),
    [
        ("outside", "staging", "Show's local path is outside"),
        ("tv", "outside", "Source file is outside"),
    ],
)
async def test_routing_refuses_to_move_across_the_boundary(
    boundary: MediaBoundary,
    folders: dict[str, Path],
    show_folder: str,
    source_folder: str,
    reason: str,
) -> None:
    source = folders[source_folder] / "ep.mkv"
    file = MagicMock(
        id=1,
        local_path=str(source),
        original_filename="ep.mkv",
        parsed_season=None,
        parsed_episode=None,
        episode_id=None,
    )
    orchestrator = RouteOrchestrator(AsyncMock(), boundary)

    outcome = await orchestrator._route_one(
        file, _show(folders[show_folder]), dry_run=False, sink=AsyncMock()
    )

    assert outcome is RouteOutcome.FAILED
    assert file.status == FileStatus.ERROR
    assert reason in file.error_message
    assert source.exists()


@pytest.mark.asyncio
async def test_routing_refuses_a_season_link_leading_outside(
    boundary: MediaBoundary, folders: dict[str, Path]
) -> None:
    show_dir = folders["tv"] / "Show"
    show_dir.mkdir()
    _link_dir(show_dir / "Season 01", folders["outside"])
    source = folders["staging"] / "new.mkv"
    source.write_bytes(b"x")
    file = MagicMock(id=1, local_path=str(source), original_filename="new.mkv", parsed_season=1)

    await RouteOrchestrator(AsyncMock(), boundary)._route_one(
        file, _show(show_dir), dry_run=False, sink=AsyncMock()
    )

    assert "Destination is outside" in file.error_message
    assert source.exists()
    assert not (folders["outside"] / "new.mkv").exists()


@pytest.mark.asyncio
async def test_reconciliation_leaves_rows_outside_the_boundary_alone(
    folders: dict[str, Path], configured: None
) -> None:
    row = MagicMock(local_path=str(folders["outside"] / "gone.mkv"), status=FileStatus.ROUTED)
    session = _session()
    session.execute.return_value.scalars.return_value.all.return_value = [row]
    session.get.return_value = MagicMock(local_path=str(folders["tv"]), content_type="tv")

    result = await reconcile_local_file_existence(session, 1)

    assert (result.marked_missing, row.status) == (0, FileStatus.ROUTED)


def test_collision_name_skips_a_dangling_link(folders: dict[str, Path]) -> None:
    season = folders["tv"] / "Show"
    season.mkdir()
    (season / "ep.mkv").write_bytes(b"x")
    gone = folders["outside"] / "gone"
    gone.mkdir()
    _link_dir(season / "ep.1.mkv", gone)
    gone.rmdir()

    unique = unique_destination(season / "ep.mkv", str(folders["staging"] / "ep.mkv"))

    assert unique.name == "ep.2.mkv"


def test_missing_library_root_does_not_list_its_parent(
    boundary: MediaBoundary, folders: dict[str, Path]
) -> None:
    missing = folders["movies"]
    (missing / "ep.mkv").unlink()
    missing.rmdir()

    with patch.object(Path, "iterdir", side_effect=AssertionError("listed outside")):
        entries = scan_show_directory(str(missing), is_allowed=boundary.in_library_path)

    assert entries == []


@pytest.mark.parametrize("sys_name", ["/etc", "..", ".", "a/b", "a\\b"])
def test_sys_name_must_be_a_single_folder_name(sys_name: str) -> None:
    with pytest.raises(ValidationError, match="single folder name"):
        ShowCreate(title="T", tmdb_id=1, sys_name=sys_name)


@pytest.mark.asyncio
async def test_reconciliation_checks_the_boundary_off_the_event_loop(
    folders: dict[str, Path], configured: None
) -> None:
    row = MagicMock(local_path=str(folders["tv"] / "ep.mkv"), status=FileStatus.ROUTED)
    session = _session()
    session.execute.return_value.scalars.return_value.all.return_value = [row]
    session.get.return_value = MagicMock(local_path=str(folders["tv"]), content_type="tv")
    threads: list[int] = []

    def _record(self: MediaBoundary, path: str) -> bool:
        threads.append(threading.get_ident())
        return True

    with patch.object(MediaBoundary, "in_media", _record):
        await reconcile_local_file_existence(session, 1)

    assert threads and threading.get_ident() not in threads
