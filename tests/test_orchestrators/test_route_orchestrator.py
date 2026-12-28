"""Tests for RouteOrchestrator (MATCHED → ROUTED file routing)."""

import shutil
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from jidou.models.downloaded_file import FileStatus
from jidou.orchestrators._events import EventSink
from jidou.orchestrators.route_orchestrator import (
    RouteOrchestrator,
    RouteOutcome,
    final_path_for,
    unique_destination,
)
from jidou.services.media_boundary import MediaBoundary

# Folders here are temporary or made up; confinement has its own tests.
pytestmark = pytest.mark.usefixtures("any_media_folder")
_BOUNDARY = MediaBoundary(library_roots=(), staging_root="")

# ---------------------------------------------------------------------------
# final_path_for unit tests
# ---------------------------------------------------------------------------


def test_final_path_tv_creates_season_subdir() -> None:
    """TV file lands in Season NN subdirectory."""
    path = final_path_for("/media/tv/Show", season=2, filename="ep.mkv")
    assert path == Path("/media/tv/Show/Season 02/ep.mkv")


def test_final_path_tv_season_zero_pads() -> None:
    """Season number is zero-padded to two digits."""
    path = final_path_for("/media/tv/Show", season=1, filename="ep.mkv")
    assert path.parts[-2] == "Season 01" and path.name == "ep.mkv"


def test_final_path_movie_lands_in_show_root() -> None:
    """Movie (is_movie=True) skips the season subdirectory."""
    path = final_path_for("/media/movies/Film", season=None, filename="film.mkv", is_movie=True)
    assert path == Path("/media/movies/Film/film.mkv")


def test_final_path_no_season_lands_in_show_root() -> None:
    """File with season=None (not a movie) lands directly under show root."""
    path = final_path_for("/media/tv/Show", season=None, filename="special.mkv")
    assert path == Path("/media/tv/Show/special.mkv")


def test_final_path_movie_with_season_still_uses_root() -> None:
    """is_movie=True takes precedence — season param is ignored."""
    path = final_path_for("/media/movies/Film", season=1, filename="film.mkv", is_movie=True)
    assert path == Path("/media/movies/Film/film.mkv")


# ---------------------------------------------------------------------------
# season_dir_name — existing "Season #" convention detection
# ---------------------------------------------------------------------------


def test_season_dir_defaults_to_padded_for_new_show(tmp_path: Path) -> None:
    """A show directory with no season subdirectories yet defaults to zero-padded."""
    show_dir = tmp_path / "Show"
    show_dir.mkdir()
    path = final_path_for(str(show_dir), season=3, filename="ep.mkv")
    assert path == show_dir / "Season 03" / "ep.mkv"


def test_season_dir_defaults_to_padded_when_show_dir_missing(tmp_path: Path) -> None:
    """A show directory that doesn't exist on disk yet still defaults to zero-padded."""
    show_dir = tmp_path / "NotYetCreated"
    path = final_path_for(str(show_dir), season=3, filename="ep.mkv")
    assert path == show_dir / "Season 03" / "ep.mkv"


def test_season_dir_reuses_existing_unpadded_directory_for_same_season(tmp_path: Path) -> None:
    """A file for a season already routed as 'Season #' lands in that same directory."""
    show_dir = tmp_path / "Show"
    (show_dir / "Season 3").mkdir(parents=True)
    path = final_path_for(str(show_dir), season=3, filename="ep.mkv")
    assert path == show_dir / "Season 3" / "ep.mkv"


def test_season_dir_reuses_existing_padded_directory_for_same_season(tmp_path: Path) -> None:
    """A file for a season already routed as 'Season ##' lands in that same directory."""
    show_dir = tmp_path / "Show"
    (show_dir / "Season 03").mkdir(parents=True)
    path = final_path_for(str(show_dir), season=3, filename="ep.mkv")
    assert path == show_dir / "Season 03" / "ep.mkv"


def test_season_dir_infers_unpadded_convention_from_sibling_seasons(tmp_path: Path) -> None:
    """A new season adopts the unpadded style already used by the show's other seasons."""
    show_dir = tmp_path / "Show"
    (show_dir / "Season 1").mkdir(parents=True)
    (show_dir / "Season 2").mkdir(parents=True)
    path = final_path_for(str(show_dir), season=3, filename="ep.mkv")
    assert path == show_dir / "Season 3" / "ep.mkv"


def test_season_dir_infers_padded_convention_from_sibling_seasons(tmp_path: Path) -> None:
    """A new season adopts the padded style already used by the show's other seasons."""
    show_dir = tmp_path / "Show"
    (show_dir / "Season 01").mkdir(parents=True)
    (show_dir / "Season 02").mkdir(parents=True)
    path = final_path_for(str(show_dir), season=3, filename="ep.mkv")
    assert path == show_dir / "Season 03" / "ep.mkv"


def test_season_dir_defaults_to_padded_on_mixed_sibling_conventions(tmp_path: Path) -> None:
    """Ambiguous sibling conventions (both styles present) fall back to zero-padded."""
    show_dir = tmp_path / "Show"
    (show_dir / "Season 1").mkdir(parents=True)
    (show_dir / "Season 02").mkdir(parents=True)
    path = final_path_for(str(show_dir), season=3, filename="ep.mkv")
    assert path == show_dir / "Season 03" / "ep.mkv"


def test_season_dir_double_digit_siblings_are_uninformative(tmp_path: Path) -> None:
    """Only double-digit season directories exist (identical either way) — defaults to padded."""
    show_dir = tmp_path / "Show"
    (show_dir / "Season 10").mkdir(parents=True)
    (show_dir / "Season 11").mkdir(parents=True)
    path = final_path_for(str(show_dir), season=3, filename="ep.mkv")
    assert path == show_dir / "Season 03" / "ep.mkv"


def test_season_dir_ignores_non_season_directories(tmp_path: Path) -> None:
    """Unrelated subdirectories (extras, specials) don't affect convention detection."""
    show_dir = tmp_path / "Show"
    (show_dir / "Season 1").mkdir(parents=True)
    (show_dir / "Extras").mkdir(parents=True)
    path = final_path_for(str(show_dir), season=2, filename="ep.mkv")
    assert path == show_dir / "Season 2" / "ep.mkv"


def test_season_dir_ten_and_above_ignores_padding_ambiguity(tmp_path: Path) -> None:
    """Season 10+ has only one possible spelling, so the unpadded convention doesn't apply."""
    show_dir = tmp_path / "Show"
    (show_dir / "Season 1").mkdir(parents=True)
    path = final_path_for(str(show_dir), season=10, filename="ep.mkv")
    assert path == show_dir / "Season 10" / "ep.mkv"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_file(
    file_id: int = 1,
    filename: str = "Show.S01E01.mkv",
    local_path: str | None = "/staging/Show.S01E01.mkv",
    status: FileStatus = FileStatus.MATCHED,
    show_id: int = 10,
    episode_id: int | None = 1,
    parsed_season: int | None = 1,
    parsed_episode: int | None = 1,
    # Matches len(b"video"), the staging content most tests in this module
    # write to disk, so the ROUTING-retry size-verification check passes by
    # default without every call site needing to pass it explicitly.
    file_size: int = 5,
) -> MagicMock:
    f = MagicMock()
    f.id = file_id
    f.original_filename = filename
    f.local_path = local_path
    f.status = status
    f.show_id = show_id
    f.episode_id = episode_id
    f.parsed_season = parsed_season
    f.parsed_episode = parsed_episode
    f.file_size = file_size
    f.error_message = None
    return f


def _make_show(
    show_id: int = 10,
    local_path: str | None = "/media/tv/Show",
    content_type: str | None = "tv",
    media_type: str = "tv",
) -> MagicMock:
    s = MagicMock()
    s.id = show_id
    s.local_path = local_path
    s.content_type = content_type
    s.media_type = media_type
    return s


def _make_episode(
    ep_id: int = 1,
    season: int = 1,
    ep_num: int = 1,
) -> MagicMock:
    e = MagicMock()
    e.id = ep_id
    e.season_number = season
    e.episode_number = ep_num
    e.file_tracked = False
    e.file_tracked_at = None
    e.tracked_filename = None
    e.tracked_source = None
    return e


def _make_session(
    file_show_pairs: list[tuple],
    ep: object = "default",
) -> MagicMock:
    """Build a mock AsyncSession for RouteOrchestrator.run().

    ``execute`` serves only the files+shows query (``.all()``); episode lookups
    by primary key go through ``session.get`` and return *ep*.
    """
    if ep == "default":
        ep = _make_episode()
    session = MagicMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()

    files_result = MagicMock()
    files_result.all.return_value = file_show_pairs

    side_effects: list = [files_result]

    session.execute = AsyncMock(side_effect=side_effects)
    # Episode lookups by primary key (``session.get``) return the same row.
    session.get = AsyncMock(return_value=ep)
    return session


# ---------------------------------------------------------------------------
# run() — no files
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_no_matched_files_returns_empty_result() -> None:
    """run() with no MATCHED files returns zeroed RouteResult."""
    files_result = MagicMock()
    files_result.all.return_value = []
    session = MagicMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.execute = AsyncMock(return_value=files_result)

    orch = RouteOrchestrator(session, _BOUNDARY)
    result = await orch.run()

    assert result.files_routed == 0
    assert result.files_failed == 0


# ---------------------------------------------------------------------------
# run() — show has no local_path
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_no_local_path_marks_error() -> None:
    """File whose show has no local_path is marked ERROR."""
    file = _make_file()
    show = _make_show(local_path=None)
    session = _make_session([(file, show)])

    orch = RouteOrchestrator(session, _BOUNDARY)
    result = await orch.run()

    assert result.files_failed == 1
    assert result.files_routed == 0
    assert file.status == FileStatus.ERROR
    assert "local_path" in (file.error_message or "")


# ---------------------------------------------------------------------------
# run() — dry_run
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_dry_run_does_not_move_files() -> None:
    """dry_run=True increments files_routed without calling shutil.move."""
    file = _make_file()
    show = _make_show()
    session = _make_session([(file, show)])

    with patch("shutil.move") as mock_move:
        orch = RouteOrchestrator(session, _BOUNDARY)
        result = await orch.run(dry_run=True)

    mock_move.assert_not_called()
    assert result.dry_run is True
    assert result.files_routed == 1


@pytest.mark.asyncio
async def test_run_dry_run_no_local_path_does_not_fail() -> None:
    """dry_run=True with missing local_path still increments routed (logs warning only)."""
    file = _make_file()
    show = _make_show(local_path=None)
    session = _make_session([(file, show)])

    orch = RouteOrchestrator(session, _BOUNDARY)
    result = await orch.run(dry_run=True)

    # dry_run skips the error branch for missing local_path
    assert result.files_routed == 0
    assert result.files_failed == 0


# ---------------------------------------------------------------------------
# run() — successful file move
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_successful_route_moves_file_and_marks_routed(tmp_path: Path) -> None:
    """A matched file is moved to its final path and marked ROUTED."""
    # Create a real staging file
    staging = tmp_path / "staging" / "Show.S01E01.mkv"
    staging.parent.mkdir()
    staging.write_bytes(b"video")

    dest_dir = tmp_path / "media" / "tv" / "Show"

    file = _make_file(local_path=str(staging))
    show = _make_show(local_path=str(dest_dir))
    ep = _make_episode()
    session = _make_session([(file, show)], ep=ep)

    orch = RouteOrchestrator(session, _BOUNDARY)
    result = await orch.run()

    assert result.files_routed == 1
    assert result.files_failed == 0
    assert file.status == FileStatus.ROUTED
    assert not staging.exists()
    expected = dest_dir / "Season 01" / "Show.S01E01.mkv"
    assert expected.exists()


@pytest.mark.asyncio
async def test_run_decodes_percent_encoded_local_path_before_move(tmp_path: Path) -> None:
    """local_path may be percent-encoded (path_transport); the real file is still found.

    Regression test / defense-in-depth: nothing currently writes an encoded
    local_path onto a MATCHED file, but this orchestrator shouldn't silently
    fail to locate the real staging file if one ever does.
    """
    from jidou.services.path_transport import encode_path_bytes

    staging = tmp_path / "staging" / "100% Complete.S01E01.mkv"
    staging.parent.mkdir()
    staging.write_bytes(b"video")

    dest_dir = tmp_path / "media" / "tv" / "Show"

    file = _make_file(
        filename="100% Complete.S01E01.mkv", local_path=encode_path_bytes(str(staging))
    )
    show = _make_show(local_path=str(dest_dir))
    ep = _make_episode()
    session = _make_session([(file, show)], ep=ep)

    orch = RouteOrchestrator(session, _BOUNDARY)
    result = await orch.run()

    assert result.files_routed == 1
    assert result.files_failed == 0
    assert file.status == FileStatus.ROUTED
    assert not staging.exists()
    expected = dest_dir / "Season 01" / "100% Complete.S01E01.mkv"
    assert expected.exists()


@pytest.mark.asyncio
async def test_run_movie_routes_to_show_root(tmp_path: Path) -> None:
    """Movie files land directly under show root (no Season NN subdirectory)."""
    staging = tmp_path / "staging" / "Film.mkv"
    staging.parent.mkdir()
    staging.write_bytes(b"video")

    dest_dir = tmp_path / "media" / "movies" / "Film"

    file = _make_file(filename="Film.mkv", local_path=str(staging), parsed_season=None)
    show = _make_show(local_path=str(dest_dir), content_type="movie", media_type="movie")
    ep = _make_episode()
    session = _make_session([(file, show)], ep=ep)

    orch = RouteOrchestrator(session, _BOUNDARY)
    result = await orch.run()

    assert result.files_routed == 1
    assert (dest_dir / "Film.mkv").exists()


# ---------------------------------------------------------------------------
# run() — file already at destination (synthetic import no-op)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_source_equals_dest_skips_move(tmp_path: Path) -> None:
    """When source path equals dest, file is marked ROUTED without shutil.move."""
    show_dir = tmp_path / "media" / "tv" / "Show" / "Season 01"
    show_dir.mkdir(parents=True)
    filepath = show_dir / "Show.S01E01.mkv"
    filepath.write_bytes(b"video")

    # File is already at its final path
    file = _make_file(local_path=str(filepath))
    show = _make_show(local_path=str(tmp_path / "media" / "tv" / "Show"))
    ep = _make_episode()
    session = _make_session([(file, show)], ep=ep)

    with patch("shutil.move") as mock_move:
        orch = RouteOrchestrator(session, _BOUNDARY)
        result = await orch.run()

    mock_move.assert_not_called()
    assert result.files_routed == 1
    assert file.status == FileStatus.ROUTED


# ---------------------------------------------------------------------------
# run() — retry path (staging gone but dest exists)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_retry_staging_gone_dest_exists(tmp_path: Path) -> None:
    """When staging is gone but dest exists, file is marked ROUTED (idempotent retry)."""
    dest_dir = tmp_path / "media" / "tv" / "Show" / "Season 01"
    dest_dir.mkdir(parents=True)
    dest_file = dest_dir / "Show.S01E01.mkv"
    dest_file.write_bytes(b"video")

    staging_path = str(tmp_path / "staging" / "Show.S01E01.mkv")
    # staging does NOT exist

    file = _make_file(local_path=staging_path)
    show = _make_show(local_path=str(tmp_path / "media" / "tv" / "Show"))
    ep = _make_episode()
    session = _make_session([(file, show)], ep=ep)

    orch = RouteOrchestrator(session, _BOUNDARY)
    result = await orch.run()

    assert result.files_routed == 1
    assert file.status == FileStatus.ROUTED
    assert file.local_path == str(dest_file)


@pytest.mark.asyncio
async def test_run_crash_before_move_does_not_orphan_file(tmp_path: Path) -> None:
    """Regression test for the RouteOrchestrator crash-safety bug: if the
    process dies before shutil.move ever runs, local_path must still point
    at the real (staging) location on the next run, not a destination the
    file was never actually moved to.

    Simulates the crash by having shutil.move raise before doing anything,
    then asserts the DB row still points at the real, current location of
    the file rather than a nonexistent destination.
    """
    staging = tmp_path / "staging" / "Show.S01E01.mkv"
    staging.parent.mkdir()
    staging.write_bytes(b"video")

    file = _make_file(local_path=str(staging))
    original_staging_path = str(staging)
    show = _make_show(local_path=str(tmp_path / "media" / "tv" / "Show"))
    ep = _make_episode()
    session = _make_session([(file, show)], ep=ep)

    with patch("shutil.move", side_effect=OSError("simulated crash before move")):
        orch = RouteOrchestrator(session, _BOUNDARY)
        result = await orch.run()

    assert result.files_failed == 1
    assert file.status == FileStatus.ERROR
    # local_path must still point at the real, current location of the file
    # (still sitting at staging, untouched) -- not the destination it was
    # never actually moved to.
    assert file.local_path == original_staging_path
    assert staging.exists()


@pytest.mark.asyncio
async def test_run_retry_dest_size_mismatch_not_assumed_to_be_prior_move(
    tmp_path: Path,
) -> None:
    """A destination collision landing exactly when a retry is in flight must
    not be misattributed to this DB row just because staging is gone and
    *some* file exists at dest -- verify the size actually matches first."""
    dest_dir = tmp_path / "media" / "tv" / "Show" / "Season 01"
    dest_dir.mkdir(parents=True)
    dest_file = dest_dir / "Show.S01E01.mkv"
    dest_file.write_bytes(b"unrelated file with a different size entirely")

    staging_path = str(tmp_path / "staging" / "Show.S01E01.mkv")
    # staging does NOT exist

    file = _make_file(local_path=staging_path, file_size=5)  # tracked size is "video" (5 bytes)
    show = _make_show(local_path=str(tmp_path / "media" / "tv" / "Show"))
    ep = _make_episode()
    session = _make_session([(file, show)], ep=ep)

    orch = RouteOrchestrator(session, _BOUNDARY)
    result = await orch.run()

    assert result.files_failed == 1
    assert file.status == FileStatus.ERROR
    assert file.local_path == staging_path
    # The unrelated file at dest must be left alone.
    assert dest_file.read_bytes() == b"unrelated file with a different size entirely"


@pytest.mark.asyncio
async def test_run_retry_dest_size_unknown_skips_verification(tmp_path: Path) -> None:
    """file_size == 0 (legacy rows predating this field) is treated as
    "unknown" and falls back to the prior, unverified retry behavior rather
    than failing every legacy row's retry."""
    dest_dir = tmp_path / "media" / "tv" / "Show" / "Season 01"
    dest_dir.mkdir(parents=True)
    dest_file = dest_dir / "Show.S01E01.mkv"
    dest_file.write_bytes(b"video")

    staging_path = str(tmp_path / "staging" / "Show.S01E01.mkv")
    # staging does NOT exist

    file = _make_file(local_path=staging_path, file_size=0)
    show = _make_show(local_path=str(tmp_path / "media" / "tv" / "Show"))
    ep = _make_episode()
    session = _make_session([(file, show)], ep=ep)

    orch = RouteOrchestrator(session, _BOUNDARY)
    result = await orch.run()

    assert result.files_routed == 1
    assert file.status == FileStatus.ROUTED
    assert file.local_path == str(dest_file)


# ---------------------------------------------------------------------------
# run() — filename collision
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_collision_appends_numeric_suffix(tmp_path: Path) -> None:
    """Destination collision results in a numeric suffix rather than overwrite."""
    show_dir = tmp_path / "media" / "tv" / "Show" / "Season 01"
    show_dir.mkdir(parents=True)
    # Pre-existing file at the expected destination
    existing = show_dir / "Show.S01E01.mkv"
    existing.write_bytes(b"existing")

    staging = tmp_path / "staging" / "Show.S01E01.mkv"
    staging.parent.mkdir()
    staging.write_bytes(b"new video")

    file = _make_file(local_path=str(staging))
    show = _make_show(local_path=str(tmp_path / "media" / "tv" / "Show"))
    ep = _make_episode()
    session = _make_session([(file, show)], ep=ep)

    orch = RouteOrchestrator(session, _BOUNDARY)
    result = await orch.run()

    assert result.files_routed == 1
    # Suffixed file should now exist
    assert (show_dir / "Show.S01E01.1.mkv").exists()
    # Original file should be untouched
    assert existing.read_bytes() == b"existing"


# ---------------------------------------------------------------------------
# run() — shutil.move failure
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_shutil_failure_marks_error(tmp_path: Path) -> None:
    """If shutil.move raises, file is marked ERROR and local_path reset to staging."""
    staging = tmp_path / "staging" / "Show.S01E01.mkv"
    staging.parent.mkdir()
    staging.write_bytes(b"video")

    file = _make_file(local_path=str(staging))
    original_staging_path = str(staging)
    show = _make_show(local_path=str(tmp_path / "media" / "tv" / "Show"))
    ep = _make_episode()
    session = _make_session([(file, show)], ep=ep)

    with patch("shutil.move", side_effect=OSError("permission denied")):
        orch = RouteOrchestrator(session, _BOUNDARY)
        result = await orch.run()

    assert result.files_failed == 1
    assert file.status == FileStatus.ERROR
    assert "permission denied" in (file.error_message or "")
    # local_path must be reset to staging so a retry can find the file
    assert file.local_path == original_staging_path


@pytest.mark.asyncio
async def test_run_copy_succeeds_but_delete_fails_marks_routed_with_warning(
    tmp_path: Path,
) -> None:
    """If the copy half of shutil.move succeeds but deleting the original fails
    (e.g. a NAS account deliberately granted no delete permission), the file is
    still marked ROUTED — with a warning event — instead of ERROR."""
    staging = tmp_path / "staging" / "Show.S01E01.mkv"
    staging.parent.mkdir()
    staging.write_bytes(b"video")

    file = _make_file(local_path=str(staging))
    show = _make_show(local_path=str(tmp_path / "media" / "tv" / "Show"))
    ep = _make_episode()
    session = _make_session([(file, show)], ep=ep)

    def _copy_then_fail_to_delete(src: str, dst: str) -> str:
        shutil.copy2(src, dst)
        raise PermissionError("delete not permitted on this share")

    events: list[tuple[str, str, dict[str, object] | None]] = []

    async def on_event(level: str, msg: str, ctx: dict[str, object] | None) -> None:
        events.append((level, msg, ctx))

    with patch("shutil.move", side_effect=_copy_then_fail_to_delete):
        orch = RouteOrchestrator(session, _BOUNDARY)
        result = await orch.run(on_event=on_event)

    assert result.files_routed == 1
    assert result.files_failed == 0
    assert file.status == FileStatus.ROUTED
    assert file.error_message is None
    assert (tmp_path / "media" / "tv" / "Show" / "Season 01" / "Show.S01E01.mkv").exists()
    # The original is left behind since it couldn't be deleted.
    assert staging.exists()

    warn_events = [e for e in events if e[0] == "warn"]
    assert len(warn_events) == 1
    assert "could not delete the original" in warn_events[0][1]


# ---------------------------------------------------------------------------
# run() — episode tracking via episode_id
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_episode_tracking_set_via_episode_id(tmp_path: Path) -> None:
    """After routing, episode tracking fields are set via file.episode_id.

    tracked_filename must be the full routed local_path, not the bare
    filename — a media player needs a real path to open, and local_path is
    already set on the file by the time tracking is recorded (regression
    test: this previously used file.original_filename unconditionally).
    """
    staging = tmp_path / "ep.mkv"
    staging.write_bytes(b"v")

    file = _make_file(filename="ep.mkv", local_path=str(staging), episode_id=5)
    show = _make_show(local_path=str(tmp_path / "show"))
    ep = _make_episode(ep_id=5)
    session = _make_session([(file, show)], ep=ep)

    orch = RouteOrchestrator(session, _BOUNDARY)
    await orch.run()

    assert ep.file_tracked is True
    assert ep.tracked_filename == str(tmp_path / "show" / "Season 01" / "ep.mkv")
    assert ep.tracked_source == "match"
    assert ep.file_tracked_at is not None


# ---------------------------------------------------------------------------
# run() — episode tracking via parsed_season / parsed_episode
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_episode_tracking_resolved_via_parsed_numbers(tmp_path: Path) -> None:
    """When episode_id is None, tracking is resolved from parsed_season/parsed_episode."""
    staging = tmp_path / "ep.mkv"
    staging.write_bytes(b"v")

    file = _make_file(
        filename="ep.mkv",
        local_path=str(staging),
        episode_id=None,
        parsed_season=1,
        parsed_episode=3,
    )
    show = _make_show(local_path=str(tmp_path / "show"))
    ep = _make_episode(ep_id=3, season=1, ep_num=3)

    # For parsed resolution path: files query + episode-by-parsed query + orphan delete
    files_result = MagicMock()
    files_result.all.return_value = [(file, show)]
    ep_result = MagicMock()
    ep_result.scalar_one_or_none.return_value = ep
    orphan_result = MagicMock()
    session = MagicMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.execute = AsyncMock(side_effect=[files_result, ep_result, ep_result, orphan_result])

    orch = RouteOrchestrator(session, _BOUNDARY)
    await orch.run()

    assert ep.file_tracked is True
    assert file.episode_id == ep.id


@pytest.mark.asyncio
async def test_run_episode_tracking_anime_falls_back_to_season_1(tmp_path: Path) -> None:
    """Anime file with no season and no absolute-number match falls back to Season 1.

    Regression test for Bug4: _update_episode_tracking previously tried
    only Episode.absolute_episode_number when parsed_season was None, with
    no further fallback -- unlike every other episode-resolution call site
    in the codebase, which all fall back to (season=1, episode_number=N)
    when the absolute lookup misses. A show whose real data doesn't
    populate absolute_episode_number (common) would silently fail to track
    here even though the episode row exists at Season 1.
    """
    staging = tmp_path / "ep.mkv"
    staging.write_bytes(b"v")

    file = _make_file(
        filename="ep.mkv",
        local_path=str(staging),
        episode_id=None,
        parsed_season=None,
        parsed_episode=13,
    )
    show = _make_show(local_path=str(tmp_path / "show"))
    ep = _make_episode(ep_id=13, season=1, ep_num=13)

    files_result = MagicMock()
    files_result.all.return_value = [(file, show)]
    absolute_miss = MagicMock()
    absolute_miss.scalar_one_or_none.return_value = None
    season_1_hit = MagicMock()
    season_1_hit.scalar_one_or_none.return_value = ep
    orphan_result = MagicMock()
    session = MagicMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.execute = AsyncMock(
        side_effect=[
            files_result,
            absolute_miss,
            season_1_hit,  # found before the move
            absolute_miss,
            season_1_hit,  # found again when tracking
            orphan_result,
        ]
    )

    orch = RouteOrchestrator(session, _BOUNDARY)
    await orch.run()

    assert ep.file_tracked is True
    assert file.episode_id == ep.id


# ---------------------------------------------------------------------------
# run() — anime absolute episode routing (parsed_season=None, episode_id set)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_anime_no_season_routes_to_season_dir_via_episode_id(tmp_path: Path) -> None:
    """Anime file with parsed_season=None but episode_id set routes to Season NN via episode row."""
    staging = tmp_path / "staging" / "[SubsPlease] Kill Ao - 12 (1080p) [9C22A8A0].mkv"
    staging.parent.mkdir()
    staging.write_bytes(b"video")

    show_dir = tmp_path / "media" / "anime" / "Kill Ao"
    file = _make_file(
        filename="[SubsPlease] Kill Ao - 12 (1080p) [9C22A8A0].mkv",
        local_path=str(staging),
        episode_id=12,
        parsed_season=None,  # LLM found no season indicator
        parsed_episode=12,
    )
    show = _make_show(local_path=str(show_dir), content_type="anime", media_type="tv")
    ep = _make_episode(ep_id=12, season=1, ep_num=12)

    # Both the season lookup and the episode tracking resolve the episode by
    # primary key (session.get); the only execute() is the files+shows query.
    session = _make_session([(file, show)], ep=ep)

    orch = RouteOrchestrator(session, _BOUNDARY)
    result = await orch.run()

    assert result.files_routed == 1
    expected = show_dir / "Season 01" / "[SubsPlease] Kill Ao - 12 (1080p) [9C22A8A0].mkv"
    assert expected.exists()
    assert ep.file_tracked is True


# ---------------------------------------------------------------------------
# run() — on_progress callback
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_on_progress_called_per_file() -> None:
    """on_progress callback is invoked once per file."""
    f1 = _make_file(file_id=1)
    f2 = _make_file(file_id=2)
    show = _make_show(local_path=None)  # no local_path → fast error path

    files_result = MagicMock()
    files_result.all.return_value = [(f1, show), (f2, show)]
    session = MagicMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.execute = AsyncMock(return_value=files_result)

    on_progress = AsyncMock()
    orch = RouteOrchestrator(session, _BOUNDARY)
    await orch.run(on_progress=on_progress)

    assert on_progress.call_count == 2
    calls = on_progress.call_args_list
    assert calls[0].args[0] == 1
    assert calls[1].args[0] == 2


# ---------------------------------------------------------------------------
# run() — on_event callback
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_on_event_called_for_skip() -> None:
    """on_event is called when a file is skipped (no local_path)."""
    file = _make_file()
    show = _make_show(local_path=None)
    session = _make_session([(file, show)])

    on_event = AsyncMock()

    orch = RouteOrchestrator(session, _BOUNDARY)
    await orch.run(on_event=on_event)

    # on_event should be called for the skipped file
    assert on_event.call_count >= 1
    # Find the skip event
    skip_calls = [c for c in on_event.call_args_list if "skip" in c[0][1].lower()]
    assert len(skip_calls) > 0


@pytest.mark.asyncio
async def test_run_on_event_called_for_dry_run() -> None:
    """on_event is called in dry_run mode with dry-run indicator."""
    file = _make_file()
    show = _make_show()
    session = _make_session([(file, show)])

    on_event = AsyncMock()

    orch = RouteOrchestrator(session, _BOUNDARY)
    await orch.run(dry_run=True, on_event=on_event)

    # on_event should be called with dry-run message
    assert on_event.call_count >= 1
    dry_run_calls = [c for c in on_event.call_args_list if "dry run" in c[0][1].lower()]
    assert len(dry_run_calls) > 0


@pytest.mark.asyncio
async def test_run_on_event_called_on_successful_route(tmp_path: Path) -> None:
    """on_event is called with success details after file is routed."""
    staging = tmp_path / "ep.mkv"
    staging.write_bytes(b"v")

    file = _make_file(filename="ep.mkv", local_path=str(staging))
    show = _make_show(local_path=str(tmp_path / "show"))
    ep = _make_episode()
    session = _make_session([(file, show)], ep=ep)

    on_event = AsyncMock()

    orch = RouteOrchestrator(session, _BOUNDARY)
    await orch.run(on_event=on_event)

    # on_event should be called with success message
    success_calls = [c for c in on_event.call_args_list if "routed" in c[0][1].lower()]
    assert len(success_calls) > 0
    # Verify context includes file_id and show name
    assert success_calls[0].args[0] == "info"  # level
    assert success_calls[0].args[2] is not None  # context dict


@pytest.mark.asyncio
async def test_run_on_event_called_on_routing_failure(tmp_path: Path) -> None:
    """on_event is called with error details if routing fails."""
    staging = tmp_path / "ep.mkv"
    staging.write_bytes(b"v")

    file = _make_file(local_path=str(staging))
    show = _make_show(local_path=str(tmp_path / "show"))
    ep = _make_episode()
    session = _make_session([(file, show)], ep=ep)

    on_event = AsyncMock()

    # Patch shutil.move to raise an error
    with patch("shutil.move", side_effect=OSError("disk full")):
        orch = RouteOrchestrator(session, _BOUNDARY)
        await orch.run(on_event=on_event)

    # on_event should be called with error message
    error_calls = [c for c in on_event.call_args_list if c[0][0] == "error"]
    assert len(error_calls) > 0
    assert "disk full" in error_calls[0].args[1]


# ---------------------------------------------------------------------------
# Characterization — ordered events and flush/commit placement per outcome
# ---------------------------------------------------------------------------


def _recording_session(
    file_show_pairs: list[tuple], ep: MagicMock | None = None
) -> tuple[MagicMock, list[str], AsyncMock]:
    """Build a session whose flush/commit and on_event calls share one ordered log."""
    session = _make_session(file_show_pairs, ep=ep)
    log: list[str] = []

    async def _flush() -> None:
        log.append("flush")

    async def _commit() -> None:
        log.append("commit")

    session.flush = AsyncMock(side_effect=_flush)
    session.commit = AsyncMock(side_effect=_commit)

    async def _event(level: str, message: str, ctx: dict) -> None:
        log.append(f"event:{level}")

    return session, log, AsyncMock(side_effect=_event)


@pytest.mark.asyncio
async def test_characterize_success_event_and_commit_order(tmp_path: Path) -> None:
    """Real route: ROUTING flush+commit, move, event, tracking, final flush+commit."""
    staging = tmp_path / "ep.mkv"
    staging.write_bytes(b"video")
    show_dir = tmp_path / "show"
    file = _make_file(filename="ep.mkv", local_path=str(staging))
    show = _make_show(local_path=str(show_dir))
    show.title = "Show"
    ep = _make_episode()
    session, log, on_event = _recording_session([(file, show)], ep=ep)

    result = await RouteOrchestrator(session, _BOUNDARY).run(on_event=on_event)

    dest = show_dir / "Season 01" / "ep.mkv"
    assert (result.files_routed, result.files_failed) == (1, 0)
    assert log == ["flush", "commit", "event:info", "flush", "commit"]
    on_event.assert_awaited_once_with(
        "info", f"Routed 'ep.mkv' \u2192 {dest}", {"file_id": 1, "show": "Show", "dest": str(dest)}
    )
    assert file.local_path == str(dest)
    assert file.status == FileStatus.ROUTED
    assert ep.file_tracked is True
    assert ep.tracked_filename == str(dest)


@pytest.mark.asyncio
async def test_characterize_retry_branch_commits_once_after_routing_commit(
    tmp_path: Path,
) -> None:
    """Retry (staging gone, dest present): one event, tracking, and a single closing commit."""
    dest_dir = tmp_path / "media" / "Season 01"
    dest_dir.mkdir(parents=True)
    dest = dest_dir / "Show.S01E01.mkv"
    dest.write_bytes(b"video")
    file = _make_file(local_path=str(tmp_path / "gone.mkv"), status=FileStatus.ROUTING)
    show = _make_show(local_path=str(tmp_path / "media"))
    ep = _make_episode()
    session, log, on_event = _recording_session([(file, show)], ep=ep)

    result = await RouteOrchestrator(session, _BOUNDARY).run(on_event=on_event)

    assert (result.files_routed, result.files_failed) == (1, 0)
    assert log == ["flush", "commit", "event:info", "flush", "commit"]
    on_event.assert_awaited_once_with(
        "info",
        f"Already routed (retry): 'Show.S01E01.mkv' \u2192 {dest}",
        {"file_id": 1, "dest": str(dest)},
    )
    assert file.local_path == str(dest)
    assert file.status == FileStatus.ROUTED
    assert ep.file_tracked is True


@pytest.mark.asyncio
async def test_characterize_already_at_destination(tmp_path: Path) -> None:
    """Source == dest: event, ROUTED, tracking, no move, local_path untouched."""
    show_dir = tmp_path / "media"
    dest = show_dir / "Season 01" / "Show.S01E01.mkv"
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"video")
    file = _make_file(local_path=str(dest))
    show = _make_show(local_path=str(show_dir))
    ep = _make_episode()
    session, log, on_event = _recording_session([(file, show)], ep=ep)

    with patch("shutil.move") as mock_move:
        result = await RouteOrchestrator(session, _BOUNDARY).run(on_event=on_event)

    mock_move.assert_not_called()
    assert result.files_routed == 1
    assert log == ["flush", "commit", "event:info", "flush", "commit"]
    on_event.assert_awaited_once_with(
        "info", "Already at destination: 'Show.S01E01.mkv'", {"file_id": 1, "dest": str(dest)}
    )
    assert file.status == FileStatus.ROUTED
    assert ep.file_tracked is True


@pytest.mark.asyncio
async def test_characterize_failure_resets_path_and_commits_error(tmp_path: Path) -> None:
    """Move failure: error event, ERROR status/message, staging path restored, final commit."""
    staging = tmp_path / "ep.mkv"
    staging.write_bytes(b"video")
    file = _make_file(filename="ep.mkv", local_path=str(staging))
    show = _make_show(local_path=str(tmp_path / "show"))
    ep = _make_episode()
    session, log, on_event = _recording_session([(file, show)], ep=ep)

    with patch("shutil.move", side_effect=OSError("disk full")):
        result = await RouteOrchestrator(session, _BOUNDARY).run(on_event=on_event)

    assert (result.files_routed, result.files_failed) == (0, 1)
    assert log == ["flush", "commit", "event:error", "flush", "commit"]
    on_event.assert_awaited_once_with(
        "error", "Failed to route 'ep.mkv': disk full", {"file_id": 1, "error": "disk full"}
    )
    assert file.status == FileStatus.ERROR
    assert file.error_message == "disk full"
    assert file.local_path == str(staging)


@pytest.mark.asyncio
async def test_characterize_no_local_path_real_run_flushes_and_commits() -> None:
    """Real run, show without local_path: warn event, ERROR, one flush+commit, failed count."""
    file = _make_file()
    show = _make_show(local_path=None)
    show.title = "Show"
    session, log, on_event = _recording_session([(file, show)])

    result = await RouteOrchestrator(session, _BOUNDARY).run(on_event=on_event)

    assert (result.files_routed, result.files_failed) == (0, 1)
    assert log == ["event:warn", "flush", "commit"]
    on_event.assert_awaited_once_with(
        "warn",
        "Skipped 'Show.S01E01.mkv': show 'Show' has no local path configured",
        {"file_id": 1, "show_id": 10},
    )
    assert file.status == FileStatus.ERROR
    assert file.error_message == "Show has no local_path configured"


@pytest.mark.asyncio
async def test_characterize_dry_run_mixed_files_never_touches_db_or_disk() -> None:
    """Dry run: routable file counts as routed, no-path file counts nowhere; no flush/commit."""
    routable = _make_file(file_id=1)
    skipped = _make_file(file_id=2)
    good_show = _make_show(show_id=10)
    bad_show = _make_show(show_id=11, local_path=None)
    bad_show.title = "Bad"
    session, log, on_event = _recording_session(
        [(routable, good_show), (skipped, bad_show)], ep=_make_episode()
    )

    with patch("shutil.move") as mock_move:
        result = await RouteOrchestrator(session, _BOUNDARY).run(dry_run=True, on_event=on_event)

    mock_move.assert_not_called()
    assert (result.files_routed, result.files_failed, result.dry_run) == (1, 0, True)
    assert log == ["event:info", "event:warn"]
    assert routable.status == FileStatus.MATCHED
    assert skipped.status == FileStatus.MATCHED


@pytest.mark.asyncio
async def test_characterize_progress_and_events_interleave_in_order(tmp_path: Path) -> None:
    """Two files in one run: progress callbacks interleave with per-file results in order."""
    s1 = tmp_path / "a.mkv"
    s1.write_bytes(b"video")
    f1 = _make_file(file_id=1, filename="a.mkv", local_path=str(s1))
    f2 = _make_file(file_id=2, filename="b.mkv", local_path=str(tmp_path / "missing.mkv"))
    show = _make_show(local_path=str(tmp_path / "show"))
    ep = _make_episode()
    session = _make_session([(f1, show), (f2, show)], ep=ep)
    order: list[str] = []

    async def _progress(cur: int, total: int, msg: str) -> None:
        order.append(f"progress:{cur}/{total}:{msg}")

    async def _event(level: str, msg: str, ctx: dict) -> None:
        order.append(f"event:{level}")

    result = await RouteOrchestrator(session, _BOUNDARY).run(on_progress=_progress, on_event=_event)

    assert (result.files_routed, result.files_failed) == (1, 1)
    assert order == [
        "progress:1/2:Routing a.mkv",
        "event:info",
        "progress:2/2:Routing b.mkv",
        "event:error",
    ]
    assert f2.status == FileStatus.ERROR
    assert f2.error_message is not None and "Staging file not found" in f2.error_message


# ---------------------------------------------------------------------------
# unique_destination / _route_one
# ---------------------------------------------------------------------------


def test_unique_destination_appends_counter(tmp_path: Path) -> None:
    """An occupied destination gets the first free ``.N`` suffix."""
    dest = tmp_path / "a.mkv"
    dest.write_bytes(b"x")
    (tmp_path / "a.1.mkv").write_bytes(b"x")

    assert unique_destination(dest, "/staging/a.mkv") == tmp_path / "a.2.mkv"


def test_unique_destination_unchanged_when_current_path_is_dest(tmp_path: Path) -> None:
    """A file already at dest is its own occupant, so dest is returned as-is."""
    dest = tmp_path / "a.mkv"
    dest.write_bytes(b"x")

    assert unique_destination(dest, str(dest)) == dest


def test_unique_destination_unchanged_when_free(tmp_path: Path) -> None:
    """A free destination is returned untouched."""
    dest = tmp_path / "a.mkv"

    assert unique_destination(dest, None) == dest


@pytest.mark.asyncio
async def test_route_one_retry_size_mismatch_is_failure(tmp_path: Path) -> None:
    """Retry whose dest holds a different-size file is FAILED and keeps the staging path."""
    dest_dir = tmp_path / "media" / "tv" / "Show" / "Season 01"
    dest_dir.mkdir(parents=True)
    (dest_dir / "Show.S01E01.mkv").write_bytes(b"unrelated file with a different size entirely")
    staging_path = str(tmp_path / "staging" / "Show.S01E01.mkv")  # does not exist

    file = _make_file(local_path=staging_path, file_size=5)
    show = _make_show(local_path=str(tmp_path / "media" / "tv" / "Show"))
    session = _make_session([(file, show)], ep=_make_episode())

    outcome = await RouteOrchestrator(session, _BOUNDARY)._route_one(
        file, show, dry_run=False, sink=EventSink(None, swallow_errors=True)
    )

    assert outcome is RouteOutcome.FAILED
    assert file.status == FileStatus.ERROR
    assert file.local_path == staging_path


@pytest.mark.asyncio
async def test_route_one_dry_run_no_local_path_is_skipped_without_commit() -> None:
    """A dry-run skip for a show without local_path counts nowhere and commits nothing."""
    file = _make_file()
    show = _make_show(local_path=None)
    session = _make_session([(file, show)])

    outcome = await RouteOrchestrator(session, _BOUNDARY)._route_one(
        file, show, dry_run=True, sink=EventSink(None, swallow_errors=True)
    )

    assert outcome is RouteOutcome.SKIPPED_NO_COMMIT
    session.commit.assert_not_awaited()
    assert file.status == FileStatus.MATCHED


@pytest.mark.asyncio
async def test_characterize_tracking_failure_after_move_counts_routed_and_failed(
    tmp_path: Path,
) -> None:
    """Tracking raising after a real move: info then error event, ERROR, staging path restored.

    The batch result has always counted this file as both routed and failed.
    """
    staging = tmp_path / "ep.mkv"
    staging.write_bytes(b"video")
    file = _make_file(filename="ep.mkv", local_path=str(staging))
    show = _make_show(local_path=str(tmp_path / "show"))
    show.title = "Show"
    session, _log, on_event = _recording_session([(file, show)], ep=_make_episode())
    # The lookup before the move succeeds; the one made while tracking fails.
    session.get = AsyncMock(side_effect=[_make_episode(), RuntimeError("db gone")])

    result = await RouteOrchestrator(session, _BOUNDARY).run(on_event=on_event)

    dest = tmp_path / "show" / "Season 01" / "ep.mkv"
    assert [c.args[0] for c in on_event.await_args_list] == ["info", "error"]
    assert on_event.await_args_list[0].args[1] == f"Routed 'ep.mkv' → {dest}"
    assert on_event.await_args_list[1].args == (
        "error",
        "Failed to route 'ep.mkv': db gone",
        {"file_id": 1, "error": "db gone"},
    )
    assert file.status == FileStatus.ERROR
    assert file.error_message == "db gone"
    assert file.local_path == str(staging)
    assert (result.files_routed, result.files_failed) == (1, 1)
