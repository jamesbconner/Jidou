"""Folder candidates for files whose own name does not identify a show.

A file keeps the full SFTP path it was found at. When the filename says nothing
about the show, the folder it sits in often does (``<scan root>/<Show>/Season 2/05.mkv``).
This module turns a path and the configured scan roots into the one folder name worth
trying. It is pure: callers decide what a candidate may match.
"""

import re
from collections.abc import Iterable, Sequence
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
        path: The folder's full ``/``-joined directory path (leading ``/``, single
            slashes), which tells apart same-named folders under different parents.
    """

    name: str
    season: int | None
    path: str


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


def folder_candidate(remote_path: str, roots: Sequence[str]) -> FolderCandidate | None:
    """Return the one folder of *remote_path* that may name its show.

    That is the file's parent folder, or, when the parent only describes a season
    (``Season 2``), the folder just above it, whose ``season`` is then set. Never
    more than one folder is offered: the scan root and everything above it are
    never considered, so a file sitting directly in its root has no candidate, and
    a root of ``/`` does not make every ancestor directory a candidate. The longest
    root that is an ancestor of the file wins, and a root of ``/`` contains every
    path (it is the default configuration).

    Args:
        remote_path: Full SFTP path of the file, ending in its filename.
        roots: Configured scan roots (``SFTP_REMOTE_PATHS``).

    Returns:
        The candidate, or ``None`` when no root contains the path or no folder
        below the root remains.

    Examples:
        >>> folder_candidate("/in/Show/Season 2/05.mkv", ["/in"])
        FolderCandidate(name='Show', season=2, path='/in/Show')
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
        return None

    season: int | None = None
    below_root = folders[len(best) :]
    for depth in range(len(below_root), 0, -1):
        name = below_root[depth - 1]
        folder_season = _season_of_folder(name)
        if folder_season is None:
            path = "/" + "/".join([*best, *below_root[:depth]])
            return FolderCandidate(name=name, season=season, path=path)
        # Season folders are skipped, and the nearest one gives the season.
        season = folder_season if season is None else season
    return None


def ids_in_folder(
    rows: Iterable[tuple[int, str]], folder_path: str, roots: Sequence[str]
) -> list[int]:
    """Return the ids of the files whose folder candidate is *folder_path*.

    Applies :func:`folder_candidate` to each file, so a listing by folder can never
    disagree with the folder the parse stage and the Resolve dialog use.

    Args:
        rows: ``(file id, remote_path)`` pairs.
        folder_path: Full path of the folder (``FolderCandidate.path``).
        roots: Configured scan roots.

    Returns:
        Ids in the order given.
    """
    wanted = "/" + "/".join(_parts(folder_path))
    return [
        file_id
        for file_id, remote_path in rows
        if (found := folder_candidate(remote_path, roots)) is not None and found.path == wanted
    ]


def is_below_scan_root(path: str, roots: Sequence[str]) -> bool:
    """Return True when *path* is strictly inside one of the scan *roots*.

    A folder candidate is always below its root, so a path that is a root, above
    one, or under none can never be one.

    Args:
        path: A ``/``-separated directory path.
        roots: Configured scan roots.

    Returns:
        Whether *path* is a proper descendant of some root.
    """
    parts = _parts(path)
    return any(
        len(parts) > len(root_parts) and parts[: len(root_parts)] == root_parts
        for root_parts in map(_parts, roots)
    )
