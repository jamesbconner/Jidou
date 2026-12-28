"""Pydantic schemas for Show API request/response validation."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from jidou.models.show import ContentType
from jidou.schemas._base import (
    MediaType,
    ORMModel,
    RequestModel,
    TmdbEpisodeRef,
    TmdbGenre,
    TmdbNetwork,
)
from jidou.schemas.episode_schema import EpisodeList
from jidou.schemas.file_schema import EpisodeBrief
from jidou.schemas.library_path import FolderName, LibraryPath


class ShowCreate(RequestModel):
    """Payload for adding a show to the database.

    All TMDB fields mirror the search/trending response so the frontend can
    pass a result card directly to ``POST /shows`` without an extra round-trip.
    ``content_type`` and ``sys_name`` are optional user-assigned fields.
    """

    tmdb_id: int
    title: str
    media_type: MediaType = "tv"
    overview: str | None = None
    poster_path: str | None = None
    backdrop_path: str | None = None
    vote_average: float | None = None
    vote_count: int = 0
    release_date: str | None = None
    original_language: str | None = None
    genres: list[dict[str, object]] | None = Field(
        default=None,
        description='TMDB genre objects: [{"id": 16, "name": "Animation"}]',
    )
    genre_ids: list[int] | None = Field(
        default=None,
        description="TMDB genre ID list from search/trending cards: [16, 18]",
    )
    origin_country: list[str] | None = Field(
        default=None,
        description='ISO 3166-1 country codes: ["JP", "US"]',
    )
    last_air_date: str | None = None
    last_episode_to_air: dict[str, object] | None = None
    next_episode_to_air: dict[str, object] | None = None
    homepage: str | None = None
    external_ids: dict[str, object] | None = None
    episode_groups: list[dict[str, object]] | None = None
    status: str | None = Field(
        default=None,
        description='TMDB show status: "Returning Series", "Ended", "Released", etc.',
    )
    in_production: bool | None = None
    number_of_seasons: int | None = None
    number_of_episodes: int | None = None
    networks: list[dict[str, object]] | None = Field(
        default=None,
        description="Broadcast networks / streaming services",
    )
    show_type: str | None = Field(
        default=None,
        description='TV series type: "Scripted", "Miniseries", "Documentary", etc.',
    )
    runtime: int | None = Field(default=None, description="Episode or movie runtime in minutes")
    tagline: str | None = None
    content_type: ContentType | None = Field(default=None, description="Routing category")
    sys_name: FolderName | None = Field(
        default=None,
        max_length=500,
        description="Windows-safe directory name; auto-derived from title if omitted",
    )
    local_path: LibraryPath | None = Field(
        default=None,
        description="Absolute path to the show's root directory on the local filesystem",
    )
    adult: bool | None = Field(
        default=None,
        description="TMDB adult-content flag; None means unknown",
    )


class ShowPatch(RequestModel):
    """Payload for partial updates to a show's user-managed fields.

    Only fields present in the request body are applied; omitted fields are
    left unchanged.  Use ``null`` to clear a field.
    """

    content_type: ContentType | None = Field(default=None, description="Routing category")
    list_poster_path: str | None = Field(
        default=None,
        description="Manual poster override (TMDB file_path) for the Shows-page card",
    )
    detail_poster_path: str | None = Field(
        default=None,
        description="Manual poster override (TMDB file_path) for the Show Details header",
    )
    banner_path: str | None = Field(
        default=None,
        description="Manual banner (backdrop) override (TMDB file_path) for the Details header",
    )
    track_missing_episodes: bool | None = Field(
        default=None,
        description="When False, this show is excluded from missing-episode counts/lists",
    )


class PosterOption(BaseModel):
    """One candidate poster from TMDB's ``/images`` endpoint."""

    file_path: str
    width: int
    height: int
    vote_average: float
    iso_639_1: str | None = Field(default=None, description="Language code, or null for textless")


class EpisodeGroupSummary(BaseModel):
    """One TMDB episode_group available for a show, from ``get_episode_groups``."""

    id: str
    name: str
    type: int
    episode_count: int
    group_count: int
    is_active: bool = Field(
        description="Whether this group is the show's current active_episode_group_id"
    )


class EpisodeGroupApplyResponse(BaseModel):
    """Response for applying an alternate episode grouping to a show.

    Tracking state that could not carry over the switch -- the new episodes
    are unrelated database rows even when their season/episode numbers
    happen to coincide with the old ones -- is persisted as an
    ``OrphanedTrackingRecord`` for manual resolution via the Data Quality
    surface, the same mechanism used after a show rematch.
    ``orphaned_file_count`` and ``orphaned_watched_count`` are reported
    separately so a client doesn't tell the user "N files need rescanning"
    when some of those N were watched-only episodes with no file at all.
    """

    episodes: list[EpisodeList]
    episodes_added: int
    episodes_removed: int
    orphaned_file_count: int
    orphaned_watched_count: int


class ShowPaths(RequestModel):
    """Payload for updating a show's local filesystem path."""

    local_path: LibraryPath | None = None


class ShowAliasesUpdate(RequestModel):
    """Payload for replacing the user-defined alias list on a show.

    Only the ``user`` source is modified; TMDB and LLM aliases are preserved
    and the flat ``aliases`` column is rebuilt as their union.
    """

    aliases: list[str] = Field(default_factory=list)


SeasonAliasName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]
SeasonNumber = Annotated[int, Field(ge=0, le=999)]


class ShowSeasonAliasesUpdate(RequestModel):
    """Payload for replacing a show's season names.

    Each entry maps a release name that means one season (for example an arc
    title such as "Example Arc-hen") to that season's number; 0 is
    Specials. The whole map is replaced, and an empty map clears it.
    """

    season_aliases: dict[SeasonAliasName, SeasonNumber] = Field(default_factory=dict)


class ShowSpecialsUpdate(RequestModel):
    """Payload for turning TMDB Specials (season 0) syncing on or off for a show."""

    enabled: bool = Field(description="True to sync season 0 episodes for this show")


class ShowRead(ORMModel):
    """Full show record returned by ``GET /shows/{id}``."""

    id: int
    tmdb_id: int
    title: str
    media_type: str
    overview: str | None = None
    poster_path: str | None = None
    backdrop_path: str | None = None
    vote_average: float | None = None
    vote_count: int
    release_date: str | None = None
    original_language: str | None = None
    cached: bool
    content_type: ContentType | None = None
    sys_name: str | None = None
    aliases: list[str] | None = None
    aliases_sources: dict[str, list[str]] | None = None
    season_aliases: dict[str, int] | None = None
    genres: list[TmdbGenre] | None = None
    origin_country: list[str] | None = None
    last_air_date: str | None = None
    last_episode_to_air: TmdbEpisodeRef | None = None
    next_episode_to_air: TmdbEpisodeRef | None = None
    homepage: str | None = None
    external_ids: dict[str, object] | None = None
    episode_groups: list[dict[str, object]] | None = None
    episode_group_map: dict[str, object] | None = None
    active_episode_group_id: str | None = None
    active_episode_group_name: str | None = None
    status: str | None = None
    in_production: bool | None = None
    number_of_seasons: int | None = None
    number_of_episodes: int | None = None
    networks: list[TmdbNetwork] | None = None
    show_type: str | None = None
    runtime: int | None = None
    tagline: str | None = None
    local_path: str | None = None
    adult: bool | None = None
    list_poster_path: str | None = None
    detail_poster_path: str | None = None
    banner_path: str | None = None
    track_missing_episodes: bool = True
    sync_specials: bool = False
    created_at: datetime
    updated_at: datetime


class AssignImportRequest(RequestModel):
    """Payload for reassigning an imported episode's tracked filename."""

    filename: str


class LinkFileRequest(RequestModel):
    """Payload for manually linking an on-disk file path to an episode.

    ``replace`` mirrors ``LinkMovieFileRequest``: when the target episode is
    already tracked, pass ``replace=True`` to unlink whatever currently
    tracks it (see ``_detach_episode_tracking``) and link *path* in its
    place, instead of getting a 422.
    """

    path: str
    replace: bool = False


class LinkMovieFileRequest(LinkFileRequest):
    """Payload for linking (or replacing) a movie's on-disk file.

    See ``POST /shows/{show_id}/link-movie-file``.
    """


class ScannedFileMatch(BaseModel):
    """One media file found while scanning a show's own local directory.

    Field name mirrors the file's proposed episode assignment. Persisting an
    accepted match reuses ``POST /shows/{show_id}/episodes/{episode_id}/link-file``
    rather than a dedicated endpoint here — this response is purely a
    read-only proposal.
    """

    path: str
    filename: str
    file_id: int | None = Field(
        default=None,
        description="The existing file record for this path when it has no episode, else null",
    )
    cleared_by_user: bool = Field(
        default=False,
        description="Changed by hand and has no episode, so it should not be confirmed in bulk",
    )
    replaces_missing: bool = Field(
        default=False,
        description=(
            "The proposed episode is tracked only by files that are gone, so linking "
            "this one needs no replace flag"
        ),
    )
    season: int | None = None
    episode_number: int | None = None
    episode: EpisodeBrief | None = Field(
        default=None, description="Proposed episode match, or null if unmatched"
    )
    status: Literal["matched", "unmatched", "conflict"] = Field(
        description=(
            "'matched': proposed episode is untracked and ready to confirm. "
            "'unmatched': no episode could be resolved for this file. "
            "'conflict': the proposed episode is already tracked by a different file."
        )
    )
    note: str | None = Field(
        default=None,
        description="Why no episode was found, when the user can do something about it",
    )


class RematchRequest(RequestModel):
    """Payload for re-matching a show to a different TMDB entry."""

    tmdb_id: int
    media_type: MediaType = "tv"
    preserve_tracking: bool = Field(
        default=True,
        description=(
            "When True (default), tracked episode data is migrated to the new TMDB entry "
            "by matching on (season_number, episode_number). Set to False for a clean-slate "
            "rematch that discards all existing tracking state."
        ),
    )


class ShowSearchResult(ORMModel):
    """One local show matched by ``GET /shows/search``."""

    id: int
    tmdb_id: int
    title: str
    media_type: str
    content_type: ContentType | None = None
    local_path: str | None = None
    sys_name: str | None = None
    poster_path: str | None = None
    release_date: str | None = None
    matched_on: Literal["title", "alias", "sys_name", "path"] = Field(
        description="Which field produced the best match",
    )


class ShowIndexEntry(ORMModel):
    """One row of ``GET /shows/index``: the lightweight library index.

    Carries only what pickers and ``tmdb_id:media_type`` library lookups need,
    so the whole library can be fetched in one cheap column-only query.
    ``local_path`` is included because the file-resolution and rematch modals
    decide whether an already-tracked show can be reused from it.
    """

    id: int
    tmdb_id: int
    title: str
    sys_name: str | None = None
    aliases: list[str] | None = None
    media_type: str
    content_type: ContentType | None = None
    local_path: str | None = None


class ShowList(ORMModel):
    """Slim show record returned by ``GET /shows``."""

    id: int
    tmdb_id: int
    title: str
    media_type: str
    poster_path: str | None = None
    list_poster_path: str | None = None
    vote_average: float | None = None
    release_date: str | None = None
    original_language: str | None = None
    content_type: ContentType | None = None
    sys_name: str | None = None
    genres: list[TmdbGenre] | None = None
    origin_country: list[str] | None = None
    last_air_date: str | None = None
    last_episode_to_air: TmdbEpisodeRef | None = None
    next_episode_to_air: TmdbEpisodeRef | None = None
    homepage: str | None = None
    external_ids: dict[str, object] | None = None
    episode_groups: list[dict[str, object]] | None = None
    episode_group_map: dict[str, object] | None = None
    status: str | None = None
    in_production: bool | None = None
    number_of_seasons: int | None = None
    number_of_episodes: int | None = None
    networks: list[TmdbNetwork] | None = None
    show_type: str | None = None
    runtime: int | None = None
    tagline: str | None = None
    local_path: str | None = None
    adult: bool | None = None
    track_missing_episodes: bool = True
    episode_count: int = 0
    watched_episode_count: int = 0
    matched_file_count: int = 0
    missing_episode_count: int = 0
    # Count of seasons (excluding season 0/specials) where every aired episode
    # is untracked. Reported as 0 when track_missing_episodes is False,
    # matching missing_episode_count.
    missing_full_season_count: int = 0
    # Aired-only totals/matches, always computed regardless of
    # track_missing_episodes (unlike the missing_* counts above).
    aired_episode_count: int = 0
    matched_episode_count: int = 0
    aired_season_count: int = 0
    matched_full_season_count: int = 0
    has_active_rss_subscription: bool = False
    # Most recent Episode.file_tracked_at across the show's episodes, i.e. when
    # an episode file was last added/matched. None if no episode has a tracked
    # file yet.
    latest_episode_added_at: datetime | None = None
    created_at: datetime
