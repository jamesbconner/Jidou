"""The single definition of an aired-but-untracked episode."""

from datetime import date

from sqlalchemy import ColumnElement

from jidou.models.episode import Episode
from jidou.services.specials import SPECIALS_SEASON


def aired_conditions(today: date) -> list[ColumnElement[bool]]:
    """Conditions for an episode that has aired (Specials excluded).

    The caller adds its own ``Episode.show_id`` correlation.

    Args:
        today: The caller's notion of today; an episode airs before it.

    Returns:
        Conditions to AND together in a ``where``.
    """
    return [Episode.season_number != SPECIALS_SEASON, Episode.air_date < today]


def aired_untracked_conditions(today: date) -> list[ColumnElement[bool]]:
    """Conditions for an aired episode with no tracked file (a "missing" episode).

    Shared by ``GET /api/shows`` (``missing_episode_count``) and the dashboard
    issues so the two cannot drift.

    Args:
        today: The caller's notion of today.

    Returns:
        Conditions to AND together in a ``where``.
    """
    return [*aired_conditions(today), Episode.file_tracked.is_(False)]
