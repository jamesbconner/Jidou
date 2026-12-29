"""Refreshing a show's episode rows from TMDB on demand, for the parse/match step."""

import logging
import time
from collections.abc import Callable
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from jidou.models.show import Show
from jidou.orchestrators.tmdb_orchestrator import TMDBOrchestrator
from jidou.services.tmdb import TMDBService

logger = logging.getLogger(__name__)


class EpisodeRefresher(Protocol):
    """Brings a show's episode rows up to date with the metadata source."""

    async def refresh_episodes(self, show: Show) -> bool:
        """Refresh *show*'s episode rows.

        Args:
            show: The show whose episodes to refresh.

        Returns:
            True when the refresh added episodes the database did not have;
            False when nothing new arrived or the refresh failed.
        """
        ...


class TMDBEpisodeRefresher:
    """:class:`EpisodeRefresher` backed by a live (cache-bypassing) TMDB episode sync.

    The sync runs in a SAVEPOINT so a failure discards only the refresh and
    leaves the caller's other pending work in the session intact. Failures are
    logged and reported as "nothing new" rather than raised, since a TMDB
    outage must not turn every unresolved file into an ERROR.

    Args:
        session: Active async SQLAlchemy session shared with the caller.
        tmdb: Configured TMDBService instance.
    """

    def __init__(self, session: AsyncSession, tmdb: TMDBService) -> None:
        self.session = session
        self.tmdb = tmdb

    async def refresh_episodes(self, show: Show) -> bool:
        """Re-sync *show*'s episodes from TMDB, bypassing the response cache.

        Args:
            show: The show whose episodes to refresh.

        Returns:
            True when the sync upserted at least one new episode row.
        """
        # Read before the sync: a rolled-back savepoint can expire the show, and
        # reading an expired attribute in an async session raises MissingGreenlet.
        show_id, title = show.id, show.title
        try:
            async with self.session.begin_nested():
                result = await TMDBOrchestrator(self.session, self.tmdb).sync_show_episodes(
                    show, bypass_cache=True
                )
        except Exception:
            # Reload first so the caller can keep reading the show's attributes.
            await self.session.refresh(show)
            logger.warning(
                "Episode refresh failed for show id=%s (%r); continuing with existing episodes",
                show_id,
                title,
                exc_info=True,
            )
            return False
        logger.info(
            "Episode refresh for show id=%s (%r): %d new episode(s)",
            show_id,
            title,
            result.episodes_upserted,
        )
        return result.episodes_upserted > 0


class CooldownEpisodeRefresher:
    """:class:`EpisodeRefresher` that asks about a show at most once per cooldown.

    Manual matches arrive one request per file, so assigning a season pack would
    otherwise re-sync the show from TMDB once for every file. The first refresh
    leaves its episodes in the database for the rest to find.

    Args:
        inner: The refresher that does the work.
        recent: When each show was last refreshed, keyed by show id. Share one
            mapping between instances for the cooldown to span requests.
        cooldown: Seconds before a show is refreshed again.
        clock: Monotonic time source.
    """

    def __init__(
        self,
        inner: EpisodeRefresher,
        recent: dict[int, float],
        cooldown: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.inner = inner
        self.recent = recent
        self.cooldown = cooldown
        self.clock = clock

    async def refresh_episodes(self, show: Show) -> bool:
        """Refresh *show*'s episodes unless that was done within the cooldown.

        Args:
            show: The show whose episodes to refresh.

        Returns:
            What the inner refresher returned, or False when it was not asked.
        """
        now = self.clock()
        last = self.recent.get(show.id)
        if last is not None and now - last < self.cooldown:
            return False
        self.recent[show.id] = now
        return await self.inner.refresh_episodes(show)


# When each show was last refreshed on demand, across requests.
recent_refreshes: dict[int, float] = {}


def cooldown_refresher(session: AsyncSession, tmdb: TMDBService) -> EpisodeRefresher:
    """Build the refresher for request handlers, one TMDB sync per show per cooldown.

    Args:
        session: Active async SQLAlchemy session shared with the caller.
        tmdb: Configured TMDBService instance.

    Returns:
        A TMDB-backed refresher whose cooldown is shared by every caller.
    """
    return CooldownEpisodeRefresher(TMDBEpisodeRefresher(session, tmdb), recent_refreshes)
