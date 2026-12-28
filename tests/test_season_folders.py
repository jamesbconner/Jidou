"""Tests for services/season_folders.py and the seasons it declares to the matchers."""

from pathlib import Path

import pytest

from jidou.services.path_parser import parse_line, scan_show_directory
from jidou.services.season_folders import season_accepts, season_of_folder


@pytest.mark.parametrize(
    ("name", "season"),
    [
        ("Season 2", 2),
        ("season 02", 2),
        ("S2", 2),
        ("S02", 2),
        ("Season 00", 0),
        ("Specials", 0),
        ("Season of Ash", None),
        ("S Club 7", None),
        ("Extras", None),
    ],
)
def test_season_of_folder(name: str, season: int | None) -> None:
    assert season_of_folder(name) == season


@pytest.mark.parametrize(
    ("declared", "found", "accepted"),
    [
        (None, 4, True),
        (1, 4, True),  # Season 1 folders hold continuously numbered shows
        (3, 3, True),
        (3, 1, False),
        (0, 0, True),
        (0, 1, False),
    ],
)
def test_season_accepts(declared: int | None, found: int, accepted: bool) -> None:
    assert season_accepts(declared, found) is accepted


@pytest.mark.parametrize(("folder", "season"), [("S2", 2), ("Specials", 0), ("Season 00", 0)])
def test_scan_reads_short_and_specials_folders(tmp_path: Path, folder: str, season: int) -> None:
    (tmp_path / folder).mkdir()
    (tmp_path / folder / "Example Show - 05.mkv").write_bytes(b"video")

    (entry,) = scan_show_directory(str(tmp_path))

    assert (entry.season, entry.season_from_folder, entry.is_absolute) == (season, True, False)


@pytest.mark.parametrize("folder", ["S2", "Specials"])
def test_import_line_reads_short_and_specials_folders(folder: str) -> None:
    entry = parse_line(f"/media/tv/Example Show/{folder}/Example Show - 05.mkv")

    assert entry is not None
    assert (entry.show_dir, entry.season_from_folder) == ("Example Show", True)


def test_a_compact_code_outside_a_season_folder_is_not_from_a_folder(tmp_path: Path) -> None:
    (tmp_path / "Example Show 212.mkv").write_bytes(b"video")

    (entry,) = scan_show_directory(str(tmp_path))

    assert (entry.season, entry.absolute_candidate, entry.season_from_folder) == (2, 212, False)
