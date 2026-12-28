"""Which season a folder name declares, and which episodes that season allows.

A season named by a folder or a filename is a statement about the file. A matcher
may fail to find an episode in that season, but it must not quietly answer with
one from another season.
"""

import re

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
