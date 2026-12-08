"""Tests for the folder candidate: which folder may name the show of a file."""

import pytest

from jidou.services.folder_routing import (
    FolderCandidate,
    folder_candidate,
    ids_in_folder,
    is_below_scan_root,
)
from jidou.services.specials import SPECIALS_SEASON


def _name(remote_path: str, roots: list[str]) -> str | None:
    found = folder_candidate(remote_path, roots)
    return None if found is None else found.name


@pytest.mark.parametrize(
    ("remote_path", "roots", "expected"),
    [
        ("/data/incoming/Show Name/05.mkv", ["/data/incoming"], "Show Name"),
        ("/data/incoming/Show Name/05.mkv", ["/data/incoming/"], "Show Name"),
        ("/r/A/B/05.mkv", ["/r"], "B"),
        ("/r/05.mkv", ["/r"], None),
        ("/x/Show/05.mkv", ["/r"], None),
        ("/r/Show/05.mkv", [], None),
        ("/r/Show/Season 1/05.mkv", ["/r", "/r/Show"], None),
        ("/data/Show/05.mkv", ["/"], "Show"),
        ("/05.mkv", ["/"], None),
        ("/r//Show//05.mkv", ["/r"], "Show"),
        ("/r/Shöw 日本/05.mkv", ["/r"], "Shöw 日本"),
        ("/r/Show/Season 2/05.mkv", ["/r"], "Show"),
    ],
)
def test_candidate_name(remote_path: str, roots: list[str], expected: str | None) -> None:
    assert _name(remote_path, roots) == expected


@pytest.mark.parametrize(
    ("season_folder", "season"),
    [("Season 2", 2), ("season 02", 2), ("S02", 2), ("s2", 2), ("Specials", SPECIALS_SEASON)],
)
def test_season_folder_is_skipped_and_gives_the_season(season_folder: str, season: int) -> None:
    got = folder_candidate(f"/r/Show/{season_folder}/05.mkv", ["/r"])
    assert got == FolderCandidate(name="Show", season=season, path="/r/Show")


def test_only_the_nearest_folder_is_a_candidate() -> None:
    """Higher folders (and the drive above a ``/`` root) are never tried."""
    assert folder_candidate("/r/Show/Season 1/Extras/05.mkv", ["/r"]) == FolderCandidate(
        "Extras", None, "/r/Show/Season 1/Extras"
    )
    assert _name("/home/user/media/Show/05.mkv", ["/"]) == "Show"


def test_a_file_in_a_season_folder_directly_under_the_root_has_no_candidate() -> None:
    assert folder_candidate("/r/Season 2/05.mkv", ["/r"]) is None


def test_a_folder_that_merely_starts_like_a_season_is_a_candidate() -> None:
    assert _name("/r/Season of Ash/05.mkv", ["/r"]) == "Season of Ash"
    assert _name("/r/S Club 7/05.mkv", ["/r"]) == "S Club 7"


@pytest.mark.parametrize(
    ("remote_path", "roots", "path"),
    [
        ("/r//Show//05.mkv", ["/r"], "/r/Show"),
        ("/data/Show/05.mkv", ["/"], "/data/Show"),
        ("/r/Show/Season 2/05.mkv", ["/r"], "/r/Show"),
        ("/r/Show/Season 1/Extras/05.mkv", ["/r"], "/r/Show/Season 1/Extras"),
    ],
)
def test_candidate_path_is_the_full_directory_of_the_folder(
    remote_path: str, roots: list[str], path: str
) -> None:
    found = folder_candidate(remote_path, roots)
    assert found is not None
    assert found.path == path


_ROWS = [
    (1, "/r/Show/Season 1/a.mkv"),
    (2, "/r/Show/Season 2/b.mkv"),
    (3, "/r/Show/Extras/c.mkv"),
    (4, "/r/Other/d.mkv"),
    (5, "/x/Show/e.mkv"),
    (6, "/r/e.mkv"),
]


@pytest.mark.parametrize(
    ("folder_path", "expected"),
    [
        ("/r/Show", [1, 2]),
        ("/r/Show/Extras", [3]),
        ("/r/Other", [4]),
        ("/x/Show", []),  # under no scan root
        ("/r", []),
        ("/nowhere", []),
    ],
)
def test_ids_in_folder_uses_the_same_rule_as_the_candidate(
    folder_path: str, expected: list[int]
) -> None:
    assert ids_in_folder(_ROWS, folder_path, ["/r"]) == expected


@pytest.mark.parametrize(
    ("path", "roots", "expected"),
    [
        ("/r/Show", ["/r"], True),
        ("/r/a/b", ["/r"], True),
        ("/r", ["/r"], False),
        ("/", ["/r"], False),
        ("/x/Show", ["/r"], False),
        ("/Show", ["/"], True),
        ("/", ["/"], False),
        ("/r/Show", [], False),
    ],
)
def test_is_below_scan_root(path: str, roots: list[str], expected: bool) -> None:
    assert is_below_scan_root(path, roots) is expected
