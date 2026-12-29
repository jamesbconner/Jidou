"""Which season a folder name declares, and which episodes that season allows.

A season named by a folder or a filename is a statement about the file. A matcher
may fail to find an episode in that season, but it must not quietly answer with
one from another season.
"""

import re
from collections.abc import Sequence

from jidou.services.specials import SPECIALS_SEASON

# "Season 2", "season 02", "S2", "S02" (whole name only, so "Season of Ash" and
# "S Club 7" stay ordinary folders) and "Specials".
_SEASON_FOLDER = re.compile(r"^(?:season\s*(\d{1,2})|s(\d{1,2}))$", re.IGNORECASE)
_SPECIALS_FOLDER = re.compile(r"^specials$", re.IGNORECASE)


def season_of_folder(name: str) -> int | None:
    """Return the season a season-describing folder stands for, else ``None``.

    Args:
        name: A single folder name.

    Returns:
        The season number (``SPECIALS_SEASON`` for ``Specials``), or ``None`` when the
        folder does not describe a season.

    Examples:
        >>> season_of_folder("S02"), season_of_folder("Specials"), season_of_folder("Extras")
        (2, 0, None)
    """
    if _SPECIALS_FOLDER.match(name):
        return SPECIALS_SEASON
    match = _SEASON_FOLDER.match(name)
    if match is None:
        return None
    return int(match.group(1) or match.group(2))


def season_of_folders(names: Sequence[str]) -> int | None:
    """Return the season the season folders on a path name.

    Args:
        names: Folder names, ordered outermost to innermost.

    Returns:
        ``SPECIALS_SEASON`` when any of them is a specials folder, else the season
        of the outermost season folder, else ``None``.

    Examples:
        >>> season_of_folders(["Season 2", "Specials"])
        0
    """
    seasons = [s for name in names if (s := season_of_folder(name)) is not None]
    if SPECIALS_SEASON in seasons:
        return SPECIALS_SEASON
    return seasons[0] if seasons else None


# A season stated in a filename: S2, S02E05, Season 2, 2nd Season.
_STATED_SEASON = re.compile(
    r"(?<![A-Za-z0-9])(?:S(\d{1,2})(?=E\d|(?![A-Za-z0-9]))"
    r"|Season[\s._-]*(\d{1,2})(?!\d)"
    r"|(\d{1,2})(?:st|nd|rd|th)[\s._-]+Season(?![A-Za-z]))",
    re.IGNORECASE,
)


def stated_season(filename: str) -> int | None:
    """Return the season *filename* states in words or ``Sxx`` form, if any.

    ``NNxNN`` notation is left to ``filename_parser.heuristic_se``.

    Args:
        filename: Name of the file.

    Returns:
        The stated season, or ``None``.
    """
    match = _STATED_SEASON.search(filename)
    if match is None:
        return None
    return int(next(group for group in match.groups() if group is not None))


def may_read_as_absolute(filename_season: int | None) -> bool:
    """Return True when a file's number may also be tried as an absolute one.

    A filename stating season 2 or later numbers within that season: reading
    ``S02E14`` as absolute episode 14 would link a not-yet-listed episode to an
    old one.

    Args:
        filename_season: Season the filename states, or ``None``.

    Returns:
        Whether an absolute-number lookup is allowed.
    """
    return filename_season is None or filename_season <= 1


def season_accepts(declared: int | None, found: int) -> bool:
    """Return True when an episode of season *found* may stand for season *declared*.

    Season 1 accepts any season: libraries commonly keep a continuously numbered
    show entirely under ``Season 1``.

    Args:
        declared: Season the folder or filename names, or ``None`` when neither does.
        found: Season of the candidate episode.

    Returns:
        Whether the candidate may be matched.
    """
    return declared is None or declared == 1 or found == declared
