"""Folder candidates for files whose own name does not identify a show.

A file keeps the full SFTP path it was found at. When the filename says nothing
about the show, the folder it sits in often does (``<scan root>/<Show>/Season 2/05.mkv``).
This module turns a path and the configured scan roots into the one folder name worth
trying. It is pure: callers decide what a candidate may match.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from jidou.services.season_folders import season_of_folder, season_of_folders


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


def _parts(path: str) -> list[str]:
    """Split a ``/``-separated path, dropping empty segments (doubled or trailing slashes)."""
    return [part for part in path.split("/") if part]


def _below_root(remote_path: str, roots: Sequence[str]) -> tuple[list[str], list[str]] | None:
    """Split the folders of *remote_path* into its scan root and what lies below it.

    Args:
        remote_path: Full SFTP path of the file, ending in its filename.
        roots: Configured scan roots; the longest one above the file wins.

    Returns:
        ``(root_parts, folders_below_root)``, or ``None`` when no root contains the path.
    """
    folders = _parts(remote_path)[:-1]
    best: list[str] | None = None
    for root in roots:
        root_parts = _parts(root)
        if folders[: len(root_parts)] == root_parts and (
            best is None or len(root_parts) > len(best)
        ):
            best = root_parts
    return None if best is None else (best, folders[len(best) :])


def folder_season(remote_path: str, roots: Sequence[str]) -> int | None:
    """Return the season named by the season folders directly above the file.

    Only the unbroken run of season folders next to the file counts: a directory
    higher up that happens to look like one (a mount called ``s3``) says nothing
    about the file.

    Args:
        remote_path: Full SFTP path of the file, ending in its filename.
        roots: Configured scan roots.

    Returns:
        The season, or ``None`` when no root contains the path or the file's own
        folder does not describe a season.

    Examples:
        >>> folder_season("/in/Show/Season 2/05.mkv", ["/in"])
        2
    """
    split = _below_root(remote_path, roots)
    if split is None:
        return None
    run: list[str] = []
    for name in reversed(split[1]):
        if season_of_folder(name) is None:
            break
        run.insert(0, name)
    return season_of_folders(run)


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
    split = _below_root(remote_path, roots)
    if split is None:
        return None
    root_parts, below_root = split

    season: int | None = None
    for depth in range(len(below_root), 0, -1):
        name = below_root[depth - 1]
        season_here = season_of_folder(name)
        if season_here is None:
            path = "/" + "/".join([*root_parts, *below_root[:depth]])
            return FolderCandidate(name=name, season=season, path=path)
        # Season folders are skipped, and the nearest one gives the season.
        season = season_here if season is None else season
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
