"""Folder candidates for files whose own name does not identify a show.

A file keeps the full SFTP path it was found at. When the filename says nothing
about the show, the folders it sits in often do (``<scan root>/<Show>/Season 2/05.mkv``).
This module turns a path and the configured scan roots into the folder names worth
trying, nearest first. It is pure: callers decide what a candidate may match.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from jidou.services.specials import SPECIALS_SEASON

# "Season 2", "season 02", "S2", "S02" (whole name only, so "Season of Ash" and
# "S Club 7" stay ordinary candidates) and "Specials".
_SEASON_FOLDER = re.compile(r"^(?:season\s*(\d{1,2})|s(\d{1,2}))$", re.IGNORECASE)
_SPECIALS_FOLDER = re.compile(r"^specials$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class FolderCandidate:
    """A folder that might name the show a file belongs to.

    Attributes:
        name: The folder's own name (not a path).
        season: Season given by the nearest season folder between the file and this
            folder, or ``None`` when there is none.
    """

    name: str
    season: int | None


def _season_of_folder(name: str) -> int | None:
    """Return the season a season-describing folder stands for, else ``None``.

    Args:
        name: A single folder name.

    Returns:
        The season number (``SPECIALS_SEASON`` for ``Specials``), or ``None`` when the
        folder does not describe a season.
    """
    if _SPECIALS_FOLDER.match(name):
        return SPECIALS_SEASON
    match = _SEASON_FOLDER.match(name)
    if match is None:
        return None
    return int(match.group(1) or match.group(2))


def _parts(path: str) -> list[str]:
    """Split a ``/``-separated path, dropping empty segments (doubled or trailing slashes)."""
    return [part for part in path.split("/") if part]


def folder_candidates(remote_path: str, roots: Sequence[str]) -> list[FolderCandidate]:
    """List the folders of *remote_path* that may name its show, nearest first.

    Only folders below the scan root that contains the file are considered; the
    root itself and everything above it never are. The longest root that is an
    ancestor of the file wins, and a root of ``/`` contains every path (it is the
    default configuration). Season folders are not candidates; they give the
    ``season`` of the candidates above them instead.

    Args:
        remote_path: Full SFTP path of the file, ending in its filename.
        roots: Configured scan roots (``SFTP_REMOTE_PATHS``).

    Returns:
        Candidates nearest first; empty when no root contains the path or the file
        sits directly in its root.

    Examples:
        >>> folder_candidates("/in/Show/Season 2/05.mkv", ["/in"])
        [FolderCandidate(name='Show', season=2)]
    """
    folders = _parts(remote_path)[:-1]
    best: list[str] | None = None
    for root in roots:
        root_parts = _parts(root)
        if folders[: len(root_parts)] == root_parts and (
            best is None or len(root_parts) > len(best)
        ):
            best = root_parts
    if best is None:
        return []

    candidates: list[FolderCandidate] = []
    season: int | None = None
    for name in reversed(folders[len(best) :]):
        folder_season = _season_of_folder(name)
        if folder_season is not None:
            # The nearest season folder wins for every candidate above it.
            season = folder_season if season is None else season
            continue
        candidates.append(FolderCandidate(name=name, season=season))
    return candidates
