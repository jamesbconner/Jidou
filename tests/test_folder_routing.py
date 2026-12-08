"""Tests for folder candidates: which folders may name the show of a file."""

import pytest

from jidou.services.folder_routing import FolderCandidate, folder_candidates
from jidou.services.specials import SPECIALS_SEASON


def _names(remote_path: str, roots: list[str]) -> list[str]:
    return [c.name for c in folder_candidates(remote_path, roots)]


@pytest.mark.parametrize(
    ("remote_path", "roots", "expected"),
    [
        ("/data/incoming/Show Name/05.mkv", ["/data/incoming"], ["Show Name"]),
        ("/data/incoming/Show Name/05.mkv", ["/data/incoming/"], ["Show Name"]),
        ("/r/A/B/05.mkv", ["/r"], ["B", "A"]),
        ("/r/05.mkv", ["/r"], []),
        ("/x/Show/05.mkv", ["/r"], []),
        ("/r/Show/05.mkv", [], []),
        ("/r/Show/Season 1/05.mkv", ["/r", "/r/Show"], []),
        ("/data/Show/05.mkv", ["/"], ["Show", "data"]),
        ("/r//Show//05.mkv", ["/r"], ["Show"]),
        ("/r/Shöw 日本/05.mkv", ["/r"], ["Shöw 日本"]),
        ("/r/Show/Season 2/05.mkv", ["/r"], ["Show"]),
    ],
)
def test_candidate_names(remote_path: str, roots: list[str], expected: list[str]) -> None:
    assert _names(remote_path, roots) == expected


@pytest.mark.parametrize(
    ("season_folder", "season"),
    [("Season 2", 2), ("season 02", 2), ("S02", 2), ("s2", 2), ("Specials", SPECIALS_SEASON)],
)
def test_season_folder_is_skipped_and_gives_the_season(season_folder: str, season: int) -> None:
    got = folder_candidates(f"/r/Show/{season_folder}/05.mkv", ["/r"])
    assert got == [FolderCandidate(name="Show", season=season)]


def test_season_is_the_nearest_season_folder_below_each_candidate() -> None:
    got = folder_candidates("/r/Show/Season 1/Extras/05.mkv", ["/r"])
    assert got == [FolderCandidate("Extras", None), FolderCandidate("Show", 1)]


def test_a_folder_that_merely_starts_like_a_season_is_a_candidate() -> None:
    assert _names("/r/Season of Ash/05.mkv", ["/r"]) == ["Season of Ash"]
    assert _names("/r/S Club 7/05.mkv", ["/r"]) == ["S Club 7"]
