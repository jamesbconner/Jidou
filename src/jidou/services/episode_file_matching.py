"""Match a parsed episode file entry to an Episode row.

Extracted from :class:`~jidou.orchestrators.path_import_orchestrator.PathImportOrchestrator`
so both bulk text-import and the show-scoped local-directory scan
(``POST /shows/{show_id}/scan-local-files``) share one matching pipeline
instead of maintaining two copies of the same lookup chain.
"""

import logging
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

from jidou.models.episode import Episode
from jidou.services.callbacks import OnEvent
from jidou.services.episode_group_mapping import resolve_declared_season
from jidou.services.episode_lookup import resolve_episode
from jidou.services.episode_match_llm import llm_match_episode, llm_parse_episode
from jidou.services.llm_service import LLMService
from jidou.services.path_parser import ParsedPathEntry
from jidou.services.path_transport import basename_any
from jidou.services.season_folders import may_read_as_absolute, season_accepts

logger = logging.getLogger(__name__)


async def _in_declared_season(
    ep: Episode, declared: int | None, filename: str, on_event: OnEvent | None
) -> bool:
    """Return True when *ep* may be matched, reporting the rejection when not.

    Args:
        ep: Candidate episode from a fallback lookup.
        declared: Season the folder or filename names, if any.
        filename: File being matched, for the report.
        on_event: Optional async callback for progress/log reporting.

    Returns:
        Whether the candidate is in an acceptable season.
    """
    if season_accepts(declared, ep.season_number):
        return True
    message = (
        f"Ignored S{ep.season_number:02d}E{ep.episode_number:02d} for {filename!r}: "
        f"the file says season {declared}"
    )
    logger.info(message)
    if on_event is not None:
        await on_event("warn", message, {"episode_id": ep.id, "declared_season": declared})
    return False


async def _llm_list_fallback(
    session: AsyncSession,
    llm: LLMService | None,
    show_id: int,
    show_title: str,
    filename: str,
    *,
    default_season: int | None,
    default_episode: int | None,
    declared_season: int | None = None,
    on_event: OnEvent | None,
) -> tuple[Episode | None, int | None, int | None]:
    """Run the LLM episode-list match and fill gaps in its answer with defaults.

    The LLM may propose only part of a season/episode (or nothing); the
    caller's best-effort values are kept for whichever half it left empty so
    the "No match" diagnostics still say what was attempted.

    Args:
        session: Active async SQLAlchemy session.
        llm: Optional LLMService; None or unavailable yields no proposal.
        show_id: Database ID of the parent show.
        show_title: Show title for the LLM prompt context.
        filename: Basename (or path) of the file being matched.
        default_season: Season reported when the LLM proposes none.
        default_episode: Episode number reported when the LLM proposes none.
        declared_season: Season the folder or filename names; a proposal from
            another season is discarded and the defaults are reported.
        on_event: Optional async callback for progress/log reporting.

    Returns:
        ``(episode, season, episode_number)`` with defaults applied.
    """
    ep, llm_season, llm_episode = await llm_match_episode(
        session, llm, show_id, show_title, filename, on_event=on_event
    )
    if ep is not None and not await _in_declared_season(ep, declared_season, filename, on_event):
        return None, default_season, default_episode
    return (
        ep,
        llm_season if llm_season is not None else default_season,
        llm_episode if llm_episode is not None else default_episode,
    )


async def _resolve_via_group_remap(
    session: AsyncSession,
    show_id: int,
    episode_group_map: dict[str, object] | None,
    season: int,
    episode: int,
) -> tuple[Episode, int, int] | None:
    """Resolve a declared season/episode TMDB does not have via its episode groups.

    Args:
        session: Active async SQLAlchemy session.
        show_id: Database ID of the parent show.
        episode_group_map: The show's stored episode-group map, or None.
        season: Declared season (> 1) that missed a direct lookup.
        episode: Declared episode number.

    Returns:
        ``(episode_row, real_season, real_episode)`` on a hit, else None.
    """
    remapped = resolve_declared_season(episode_group_map, season, episode)
    if remapped is None:
        return None
    real_season, real_episode = remapped
    remapped_ep = await resolve_episode(session, show_id, real_season, real_episode)
    if remapped_ep is None:
        return None
    return remapped_ep, real_season, real_episode


async def resolve_with_season(
    session: AsyncSession,
    show_id: int,
    episode_group_map: dict[str, object] | None,
    season: int,
    episode: int,
) -> tuple[Episode, int, int] | None:
    """Resolve a declared season/episode directly, then (season > 1) via episode groups.

    Args:
        session: Active async SQLAlchemy session.
        show_id: Database ID of the parent show.
        episode_group_map: The show's stored episode-group map, or None.
        season: Declared season.
        episode: Declared episode number.

    Returns:
        ``(episode_row, season, episode_number)`` on a hit, else None.
    """
    ep = await resolve_episode(session, show_id, season, episode)
    if ep is not None:
        return ep, season, episode
    if season > 1:
        return await _resolve_via_group_remap(session, show_id, episode_group_map, season, episode)
    return None


async def resolve_by_number(
    session: AsyncSession,
    show_id: int,
    episode_group_map: dict[str, object] | None,
    season: int | None,
    episode: int,
    *,
    declared: int | None,
    filename: str,
    absolute: int | None = None,
    try_absolute: bool = True,
    on_event: OnEvent | None = None,
) -> tuple[Episode, int | None, int] | None:
    """Look an episode up by its numbers: season, then episode groups, then absolute.

    Shared by both matchers so a file resolves the same way whether it was parsed
    after a download or found on disk.

    Args:
        session: Active async SQLAlchemy session.
        show_id: Database ID of the parent show.
        episode_group_map: The show's stored episode-group map, or None.
        season: Season to look up, or None for an absolute number.
        episode: Episode number.
        declared: Season the folder or filename names; an absolute hit in another
            season is rejected (see :func:`season_accepts`).
        filename: File being matched, for the rejection report.
        absolute: Number to try as an absolute one; defaults to *episode*.
        try_absolute: False to look up the season and its episode groups only.
        on_event: Optional async callback for progress/log reporting.

    Returns:
        ``(episode_row, season, episode_number)`` on a hit, else None. The numbers
        are the remapped ones after an episode-group hit, else those passed in.
    """
    if season is not None:
        season_hit = await resolve_with_season(session, show_id, episode_group_map, season, episode)
        if season_hit is not None:
            return season_hit

    # The number may be a continuous absolute count (a show with every episode in
    # Season 01, or an ambiguous compact code).
    if not try_absolute:
        return None
    ep = await resolve_episode(session, show_id, None, episode if absolute is None else absolute)
    if ep is not None and await _in_declared_season(ep, declared, filename, on_event):
        return ep, season, episode
    return None


async def resolve_by_number_with_refresh(
    session: AsyncSession,
    show_id: int,
    episode_group_map: dict[str, object] | None,
    season: int | None,
    episode: int,
    *,
    refresh: Callable[[], Awaitable[bool]] | None,
    filename_season: int | None,
    declared: int | None,
    filename: str,
    absolute: int | None = None,
    on_event: OnEvent | None = None,
) -> tuple[Episode, int | None, int] | None:
    """:func:`resolve_by_number`, refreshing the show's episodes before guessing.

    With a refresher, a miss on the season (and its episode groups) refreshes and
    retries before the number is read as an absolute one, so a newly aired episode
    is not mistaken for an old one. Without a season the absolute number is the
    only lookup there is, so it runs on both sides of the refresh.

    Args:
        session: Active async SQLAlchemy session.
        show_id: Database ID of the parent show.
        episode_group_map: The show's stored episode-group map, or None.
        season: Season to look up, or None for an absolute number.
        episode: Episode number.
        refresh: Refreshes the show's episodes, returning True when new ones
            arrived; None to look up the stored episodes only.
        filename_season: Season the filename states; 2 or later is never read
            as an absolute number.
        declared: Season the folder or filename names; see :func:`resolve_by_number`.
        filename: File being matched, for the rejection report.
        absolute: Number to try as an absolute one; defaults to *episode*.
        on_event: Optional async callback for progress/log reporting.

    Returns:
        ``(episode_row, season, episode_number)`` on a hit, else None.
    """
    may_be_absolute = season is None or may_read_as_absolute(filename_season)

    async def lookup(try_absolute: bool) -> tuple[Episode, int | None, int] | None:
        return await resolve_by_number(
            session,
            show_id,
            episode_group_map,
            season,
            episode,
            declared=declared,
            filename=filename,
            absolute=absolute,
            try_absolute=try_absolute,
            on_event=on_event,
        )

    if refresh is None:
        return await lookup(may_be_absolute)

    before_guessing = season is None
    hit = await lookup(before_guessing)
    if hit is None and await refresh():
        hit = await lookup(before_guessing)
    if hit is None and season is not None and may_be_absolute:
        hit = await lookup(True)
    return hit


async def match_entry_to_episode(
    session: AsyncSession,
    llm: LLMService | None,
    show_id: int,
    show_title: str,
    entry: ParsedPathEntry,
    episode_group_map: dict[str, object] | None = None,
    on_event: OnEvent | None = None,
    refresh: Callable[[], Awaitable[bool]] | None = None,
) -> tuple[Episode | None, int | None, int | None]:
    """Match a parsed path entry to an Episode row.

    Lookup priority:
    1. If regex gave no episode, ask the LLM to parse season/episode from
       the filename alone (lightweight prompt, no episode list needed).
       If that also finds no episode number, step 5 (episode-list title
       match) is tried immediately as a last resort before giving up.
    2. Season + episode DB match (standard S##E## lookup).
    3. On a season>1 miss: episode_groups-based remap — resolves a
       declared season/episode that doesn't exist in TMDB's real
       structure (e.g. a fansub cour-folder for a show TMDB tracks as one
       absolute season) via
       :func:`~jidou.services.episode_group_mapping.resolve_declared_season`.
    4. Absolute episode number column (populated from TMDB episode_groups
       during sync — see :mod:`~jidou.services.episode_group_mapping`).
    5. LLM episode-list match — filename + full episode list sent to the LLM.

    A hit from step 4 or 5 is kept only if
    :func:`~jidou.services.season_folders.season_accepts` allows its season,
    so a season named by the folder or filename is never silently crossed. A
    season guessed from a compact code outside any season folder names nothing.

    Steps 3-4 are only reachable past step 2's miss; step 4 is also tried
    directly when the entry carries no season at all, using
    ``entry.absolute_candidate`` when set (the raw joined number from an
    ambiguous compact-code guess, e.g. "212" guessed as S02E12) or the
    bare episode number otherwise.

    Args:
        session: Active async SQLAlchemy session.
        llm: Optional LLMService; without it (or if unavailable) only the
            heuristic/DB lookup paths run.
        show_id: Database ID of the parent show.
        show_title: Show title for the LLM prompt context.
        entry: Parsed entry describing the file's position.
        episode_group_map: The show's ``episode_group_map`` (from
            :func:`~jidou.services.episode_group_mapping.to_storage_map`),
            or None if never built.
        on_event: Optional async callback ``(level, msg, ctx)`` for
            progress/log reporting.
        refresh: Refreshes the show's episodes after a season miss, before the
            absolute and LLM fallbacks (see :func:`resolve_by_number_with_refresh`).

    Returns:
        ``(episode, season, episode_number)`` where ``episode`` is the
        matching :class:`Episode` or None, and ``season``/``episode_number``
        are the best-effort season/episode this attempt resolved to —
        including any LLM adjustment — for callers to log accurately even
        when no match was found.
    """
    season = entry.season
    episode = entry.episode
    filename_season = entry.filename_season
    filename = basename_any(entry.raw_path)

    if episode is None:
        llm_season, llm_episode = await llm_parse_episode(llm, filename, season, on_event=on_event)
        # The directory/regex season wins; the LLM's only fills a gap. Resolved
        # before the fallback so a title match that proposes no season still
        # reports the best season known so far.
        if season is None:
            season = filename_season = llm_season
        if llm_episode is None:
            # No number anywhere in the filename, and the LLM couldn't parse
            # one either — last resort: match by title against the show's
            # full episode list before giving up entirely.
            # The LLM must pick from a current list.
            if refresh is not None and llm is not None and llm.is_available():
                await refresh()
            return await _llm_list_fallback(
                session,
                llm,
                show_id,
                show_title,
                filename,
                default_season=season,
                default_episode=None,
                declared_season=season,
                on_event=on_event,
            )
        episode = llm_episode

    guessed = entry.absolute_candidate is not None and not entry.season_from_folder
    declared = None if guessed else season

    hit = await resolve_by_number_with_refresh(
        session,
        show_id,
        episode_group_map,
        season,
        episode,
        refresh=refresh,
        filename_season=filename_season,
        declared=declared,
        filename=filename,
        absolute=entry.absolute_candidate,
        on_event=on_event,
    )
    if hit is not None:
        return hit

    return await _llm_list_fallback(
        session,
        llm,
        show_id,
        show_title,
        filename,
        default_season=season,
        default_episode=episode,
        declared_season=declared,
        on_event=on_event,
    )
