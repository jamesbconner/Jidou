"""Where a media file belongs inside a show's library folder."""

import re
from pathlib import Path

from jidou.services.season_folders import season_of_folder

_SEASON_DIR_RE = re.compile(r"^Season\s+(\d+)$")


def _subfolders(show_dir: Path) -> list[str]:
    """Return the sorted names of *show_dir*'s subfolders, or none if it cannot be read."""
    try:
        return sorted(p.name for p in show_dir.iterdir() if p.is_dir())
    except OSError:
        return []


def season_dir_name(show_dir: Path, season: int) -> str:
    """Determine the season directory name to use, honouring an existing convention.

    Some shows have season directories named "Season #" (no zero-padding)
    rather than the default "Season ##" — a mix that can happen when a show
    was seeded or imported before this convention was adopted, or just
    matches how the source distributed it. This is only ambiguous for
    single-digit seasons (2 digits and up look identical either way), so:

    1. If a directory for *this exact season* already exists, in either
       format, reuse it — a season already in progress must never get a
       second, differently-formatted directory partway through.
    2. Otherwise, infer the convention from the show's other single-digit
       season directories, so a show with "Season 1"/"Season 2" gets
       "Season 3" for newly arrived episodes instead of "Season 03".
    3. Default to zero-padded "Season NN" when there is no existing
       directory to reuse and no convention to infer (new show, or only
       double-digit seasons present so far).

    Args:
        show_dir: The show's root directory on the local filesystem.
        season: The season number being routed.

    Returns:
        The directory name to use, e.g. ``"Season 03"`` or ``"Season 3"``.
    """
    padded = f"Season {season:02d}"
    unpadded = f"Season {season}"

    if season < 10 and (show_dir / unpadded).is_dir():
        return unpadded
    if (show_dir / padded).is_dir():
        return padded

    entries = _subfolders(show_dir)

    # "S2" or "Specials" already holds this season: never start a second folder.
    existing = next((name for name in entries if season_of_folder(name) == season), None)
    if existing is not None:
        return existing

    saw_unpadded = False
    saw_padded = False
    for name in entries:
        match = _SEASON_DIR_RE.match(name)
        if not match:
            continue
        num_str = match.group(1)
        if int(num_str) >= 10:
            continue  # Same spelling either way — not informative.
        if len(num_str) == 1:
            saw_unpadded = True
        elif num_str.startswith("0"):
            saw_padded = True

    return unpadded if saw_unpadded and not saw_padded else padded


def final_path_for(
    show_local_path: str,
    season: int | None,
    filename: str,
    is_movie: bool = False,
) -> Path:
    """Compute the final routed path for a MATCHED file.

    TV/anime episodes land in ``show_local_path/Season NN/filename`` (or
    ``Season N`` when that's the convention already established for this
    show — see :func:`season_dir_name`). Movies land directly in
    ``show_local_path/filename``. Files with no season number are placed at
    the show root.

    Args:
        show_local_path: Root directory for the show on the local filesystem.
        season: Season number, or None for movies or unidentified season.
        filename: The bare filename (no directory component).
        is_movie: Whether this file is a movie (skips season directory).

    Returns:
        Absolute :class:`Path` for the final destination.
    """
    base = Path(show_local_path)
    if is_movie or season is None:
        return base / filename
    return base / season_dir_name(base, season) / filename


def unique_destination(dest: Path, current_local_path: str | None) -> Path:
    """Return a destination that will not overwrite a different existing file.

    If *dest* is occupied by a file other than the one being routed, a numeric
    suffix (``name.1.ext``, ``name.2.ext``, ...) is added until the path is free.

    Args:
        dest: The preferred destination path.
        current_local_path: The file's current ``local_path``. When it already
            equals *dest* the file is its own occupant and *dest* is returned
            unchanged.

    Returns:
        *dest* itself, or the first free suffixed sibling of it.
    """

    def _occupied(path: Path) -> bool:
        # exists() is False for a dangling link, which a copy would follow.
        return path.exists() or path.is_symlink() or path.is_junction()

    if not _occupied(dest) or str(current_local_path) == str(dest):
        return dest
    counter = 1
    candidate = dest
    while _occupied(candidate):
        candidate = dest.parent / f"{dest.stem}.{counter}{dest.suffix}"
        counter += 1
    return candidate
