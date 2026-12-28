"""Tests for the /shows API routes."""

import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from jidou.main import app
from jidou.models.downloaded_file import MatchedBy
from jidou.models.episode import Episode
from jidou.models.show import Show

# Folders here are temporary or made up; confinement has its own tests.
pytestmark = pytest.mark.usefixtures("any_media_folder")


def _make_tmdb_mock() -> AsyncMock:
    """Return an AsyncMock TMDB service with common supplemental calls pre-configured.

    Without this, AsyncMock's auto-created child mocks for
    get_alternative_titles/get_external_ids/get_episode_groups return bogus
    AsyncMock objects instead of dicts -- either leaving unawaited coroutines
    that cascade as ERROR-at-setup failures in subsequent tests, or failing
    Pydantic response validation when a route serializes the mocked field.
    """
    mock = AsyncMock()
    mock.get_details = AsyncMock(return_value={})
    mock.get_alternative_titles = AsyncMock(return_value={"results": []})
    mock.get_external_ids = AsyncMock(return_value={})
    mock.get_episode_groups = AsyncMock(return_value={"results": []})
    mock.get_show_seasons = AsyncMock(return_value={"seasons": []})
    mock.get_season_details = AsyncMock(return_value={"episodes": []})
    return mock


def _make_show(
    *,
    id: int = 1,
    tmdb_id: int = 100,
    title: str = "Test Show",
    media_type: str = "tv",
    local_path: str | None = None,
    track_missing_episodes: bool = True,
    banner_path: str | None = None,
) -> MagicMock:
    """Build a minimal Show mock suitable for route responses."""
    from datetime import UTC, datetime

    s = MagicMock(spec=Show)
    s.id = id
    s.tmdb_id = tmdb_id
    s.title = title
    s.media_type = media_type
    s.overview = None
    s.poster_path = None
    s.backdrop_path = None
    s.vote_average = None
    s.vote_count = 0
    s.release_date = None
    s.original_language = None
    s.cached = False
    s.content_type = None
    s.sys_name = None
    s.aliases = None
    s.aliases_sources = None
    s.season_aliases = None
    s.genres = None
    s.origin_country = None
    s.last_air_date = None
    s.last_episode_to_air = None
    s.next_episode_to_air = None
    s.homepage = None
    s.external_ids = None
    s.episode_groups = None
    s.episode_group_map = None
    s.active_episode_group_id = None
    s.active_episode_group_name = None
    s.status = None
    s.in_production = None
    s.number_of_seasons = None
    s.number_of_episodes = None
    s.networks = None
    s.show_type = None
    s.runtime = None
    s.tagline = None
    s.local_path = local_path
    s.list_poster_path = None
    s.detail_poster_path = None
    s.banner_path = banner_path
    s.track_missing_episodes = track_missing_episodes
    s.sync_specials = False
    s.created_at = datetime.now(UTC)
    s.updated_at = datetime.now(UTC)
    return s


def _make_episode(*, id: int = 10, show_id: int = 1) -> MagicMock:
    """Build a minimal Episode mock."""
    from datetime import UTC, datetime

    ep = MagicMock(spec=Episode)
    ep.id = id
    ep.show_id = show_id
    ep.tmdb_id = 5000
    ep.season_number = 1
    ep.episode_number = 1
    ep.name = "Pilot"
    ep.overview = None
    ep.air_date = None
    ep.runtime = None
    ep.absolute_episode_number = None
    ep.episode_type = None
    ep.still_path = None
    ep.file_tracked = False
    ep.tracked_filename = None
    ep.tracked_source = None
    ep.watched = False
    ep.watched_at = None
    ep.created_at = datetime.now(UTC)
    ep.updated_at = datetime.now(UTC)
    return ep


def _session_override(
    single: MagicMock | None = None,
    many: list[MagicMock] | None = None,
    has_active_rss: bool = False,
    watched_count: int = 0,
    missing_count: int = 0,
    full_season_count: int = 0,
    aired_count: int = 0,
    matched_ep_count: int = 0,
    aired_season_count: int = 0,
    matched_full_season_count: int = 0,
    latest_episode_added_at: datetime | None = None,
) -> type[AsyncMock]:
    """Return a FastAPI dependency override that yields a mock session.

    The override returns *many* for scalars().all() and *single* for
    scalar_one_or_none().  Pass a second MagicMock as *single* to handle
    two consecutive selects (e.g. show-exists check + episode list).
    """

    async def _mock_session() -> AsyncMock:
        session = AsyncMock()
        result = MagicMock()
        items = many or ([single] if single else [])
        result.scalar_one_or_none.return_value = single
        result.scalars.return_value.all.return_value = items
        # list_shows returns (show, ep_count, watched_ep_count, file_count,
        # missing_ep_count, missing_full_season_count, aired_ep_count,
        # matched_ep_count, aired_season_count, matched_full_season_count,
        # has_active_rss, latest_episode_added_at) tuples via .all()
        result.all.return_value = [
            (
                item,
                0,
                watched_count,
                0,
                missing_count,
                full_season_count,
                aired_count,
                matched_ep_count,
                aired_season_count,
                matched_full_season_count,
                has_active_rss,
                latest_episode_added_at,
            )
            for item in items
        ]
        session.execute = AsyncMock(return_value=result)
        session.flush = AsyncMock()
        session.refresh = AsyncMock()
        session.delete = AsyncMock()
        yield session

    return _mock_session  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# GET /api/shows
# ---------------------------------------------------------------------------


def test_list_shows_returns_200() -> None:
    """GET /api/shows must return a list."""
    from jidou.database import get_session

    show = _make_show()
    app.dependency_overrides[get_session] = _session_override(many=[show])
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        body = response.json()
        assert isinstance(body, list)
        assert body[0]["tmdb_id"] == 100
    finally:
        app.dependency_overrides.clear()


def test_list_shows_empty_returns_empty_list() -> None:
    """GET /api/shows with no records returns []."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(many=[])
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        assert response.json() == []
    finally:
        app.dependency_overrides.clear()


def test_list_shows_surfaces_active_rss_subscription_flag() -> None:
    """has_active_rss_subscription reflects the correlated EXISTS subquery per show."""
    from jidou.database import get_session

    show = _make_show()
    app.dependency_overrides[get_session] = _session_override(many=[show], has_active_rss=True)
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        assert response.json()[0]["has_active_rss_subscription"] is True
    finally:
        app.dependency_overrides.clear()


def test_list_shows_defaults_active_rss_subscription_to_false() -> None:
    """A show with no active/enabled subscription reports has_active_rss_subscription=False."""
    from jidou.database import get_session

    show = _make_show()
    app.dependency_overrides[get_session] = _session_override(many=[show])
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        assert response.json()[0]["has_active_rss_subscription"] is False
    finally:
        app.dependency_overrides.clear()


def test_list_shows_surfaces_watched_episode_count() -> None:
    """watched_episode_count reflects the correlated count subquery per show."""
    from jidou.database import get_session

    show = _make_show()
    app.dependency_overrides[get_session] = _session_override(many=[show], watched_count=3)
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        assert response.json()[0]["watched_episode_count"] == 3
    finally:
        app.dependency_overrides.clear()


def test_list_shows_surfaces_missing_episode_count() -> None:
    """missing_episode_count reflects the correlated count subquery per show."""
    from jidou.database import get_session

    show = _make_show()
    app.dependency_overrides[get_session] = _session_override(many=[show], missing_count=5)
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        assert response.json()[0]["missing_episode_count"] == 5
    finally:
        app.dependency_overrides.clear()


def test_list_shows_surfaces_missing_full_season_count() -> None:
    """missing_full_season_count reflects the correlated season-aggregation subquery."""
    from jidou.database import get_session

    show = _make_show()
    app.dependency_overrides[get_session] = _session_override(many=[show], full_season_count=2)
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        assert response.json()[0]["missing_full_season_count"] == 2
    finally:
        app.dependency_overrides.clear()


def test_list_shows_zeroes_missing_full_season_count_when_tracking_disabled() -> None:
    """A show with track_missing_episodes=False always reports missing_full_season_count=0."""
    from jidou.database import get_session

    show = _make_show(track_missing_episodes=False)
    app.dependency_overrides[get_session] = _session_override(many=[show], full_season_count=2)
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        assert response.json()[0]["missing_full_season_count"] == 0
    finally:
        app.dependency_overrides.clear()


def test_list_shows_zeroes_missing_episode_count_when_tracking_disabled() -> None:
    """A show with track_missing_episodes=False always reports missing_episode_count=0."""
    from jidou.database import get_session

    show = _make_show(track_missing_episodes=False)
    app.dependency_overrides[get_session] = _session_override(many=[show], missing_count=5)
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        assert response.json()[0]["missing_episode_count"] == 0
    finally:
        app.dependency_overrides.clear()


def test_list_shows_surfaces_aired_episode_count() -> None:
    """aired_episode_count reflects the correlated aired-count subquery per show."""
    from jidou.database import get_session

    show = _make_show()
    app.dependency_overrides[get_session] = _session_override(many=[show], aired_count=12)
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        assert response.json()[0]["aired_episode_count"] == 12
    finally:
        app.dependency_overrides.clear()


def test_list_shows_surfaces_matched_episode_count() -> None:
    """matched_episode_count reflects the correlated aired-and-tracked count subquery."""
    from jidou.database import get_session

    show = _make_show()
    app.dependency_overrides[get_session] = _session_override(many=[show], matched_ep_count=9)
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        assert response.json()[0]["matched_episode_count"] == 9
    finally:
        app.dependency_overrides.clear()


def test_list_shows_surfaces_aired_season_count() -> None:
    """aired_season_count reflects the correlated season-aggregation subquery."""
    from jidou.database import get_session

    show = _make_show()
    app.dependency_overrides[get_session] = _session_override(many=[show], aired_season_count=4)
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        assert response.json()[0]["aired_season_count"] == 4
    finally:
        app.dependency_overrides.clear()


def test_list_shows_surfaces_matched_full_season_count() -> None:
    """matched_full_season_count reflects the correlated season-aggregation subquery."""
    from jidou.database import get_session

    show = _make_show()
    app.dependency_overrides[get_session] = _session_override(
        many=[show], matched_full_season_count=3
    )
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        assert response.json()[0]["matched_full_season_count"] == 3
    finally:
        app.dependency_overrides.clear()


def test_list_shows_does_not_zero_aired_or_matched_counts_when_tracking_disabled() -> None:
    """aired_*/matched_* counts stay populated even when track_missing_episodes=False.

    Unlike missing_episode_count/missing_full_season_count, these are
    informational totals, not part of the missing-tracking feature.
    """
    from jidou.database import get_session

    show = _make_show(track_missing_episodes=False)
    app.dependency_overrides[get_session] = _session_override(
        many=[show],
        aired_count=12,
        matched_ep_count=9,
        aired_season_count=4,
        matched_full_season_count=3,
    )
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        body = response.json()[0]
        assert body["aired_episode_count"] == 12
        assert body["matched_episode_count"] == 9
        assert body["aired_season_count"] == 4
        assert body["matched_full_season_count"] == 3
    finally:
        app.dependency_overrides.clear()


def test_list_shows_surfaces_latest_episode_added_at() -> None:
    """latest_episode_added_at reflects the correlated MAX(file_tracked_at) subquery."""
    from jidou.database import get_session

    show = _make_show()
    added_at = datetime(2024, 6, 1, tzinfo=UTC)
    app.dependency_overrides[get_session] = _session_override(
        many=[show], latest_episode_added_at=added_at
    )
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        assert response.json()[0]["latest_episode_added_at"] == "2024-06-01T00:00:00Z"
    finally:
        app.dependency_overrides.clear()


def test_list_shows_defaults_latest_episode_added_at_to_none() -> None:
    """A show with no tracked episode files reports latest_episode_added_at=None."""
    from jidou.database import get_session

    show = _make_show()
    app.dependency_overrides[get_session] = _session_override(many=[show])
    try:
        response = TestClient(app).get("/api/shows")
        assert response.status_code == 200
        assert response.json()[0]["latest_episode_added_at"] is None
    finally:
        app.dependency_overrides.clear()


def test_list_shows_rejects_unknown_sort_value() -> None:
    """An invalid sort key is rejected by the pattern-constrained query param."""
    response = TestClient(app).get("/api/shows", params={"sort": "not_a_real_sort"})
    assert response.status_code == 422


def test_list_shows_accepts_episodes_added_desc_sort() -> None:
    """sort=episodes_added_desc is a valid, accepted sort key."""
    from jidou.database import get_session

    show = _make_show()
    app.dependency_overrides[get_session] = _session_override(many=[show])
    try:
        response = TestClient(app).get("/api/shows", params={"sort": "episodes_added_desc"})
        assert response.status_code == 200
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# POST /api/shows
# ---------------------------------------------------------------------------


def test_create_show_returns_201_on_new() -> None:
    """POST /api/shows with a new TMDB ID must return 201."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(tmdb_id=999)

    async def _new_session() -> AsyncMock:
        session = AsyncMock()
        # First execute (check duplicate): returns None (no existing show)
        # Second flush() populates id on the object → simulate via side_effect
        result_no_hit = MagicMock()
        result_no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=result_no_hit)
        session.flush = AsyncMock()
        session.add = MagicMock()

        # After flush, the Show object needs its id set.  We can't do that
        # without an actual DB, so return a pre-built mock from `add`.
        async def _flush_side_effect() -> None:
            session.add.call_args[0][0].id = show.id
            session.add.call_args[0][0].created_at = show.created_at
            session.add.call_args[0][0].updated_at = show.updated_at

        session.flush.side_effect = _flush_side_effect
        yield session

    app.dependency_overrides[get_session] = _new_session
    app.dependency_overrides[get_tmdb] = _make_tmdb_mock
    try:
        response = TestClient(app).post(
            "/api/shows",
            json={"tmdb_id": 999, "title": "New Show", "media_type": "tv"},
        )
        assert response.status_code == 201
    finally:
        app.dependency_overrides.clear()


def test_create_show_stores_adult_flag() -> None:
    """POST /api/shows with adult=true constructs the Show with adult=True.

    The adult flag now comes from the full TMDB details fetch (like every
    other TMDB-sourced field) rather than the search-card payload, so the
    mocked details response — not the request body — is what carries it.
    """
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    async def _new_session() -> AsyncMock:
        session = AsyncMock()
        result_no_hit = MagicMock()
        result_no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=result_no_hit)

        async def _flush() -> None:
            obj = session.add.call_args[0][0]
            obj.id = 998
            from datetime import UTC, datetime

            obj.created_at = datetime.now(UTC)
            obj.updated_at = datetime.now(UTC)

        session.flush = AsyncMock(side_effect=_flush)
        session.add = MagicMock()
        yield session

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value={"adult": True})

    app.dependency_overrides[get_session] = _new_session
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        response = TestClient(app).post(
            "/api/shows",
            json={"tmdb_id": 998, "title": "Adult Show", "media_type": "tv", "adult": True},
        )
        assert response.status_code == 201
        assert response.json()["adult"] is True
    finally:
        app.dependency_overrides.clear()


def test_create_show_returns_existing_if_duplicate_tmdb_id() -> None:
    """POST /api/shows with a duplicate TMDB ID must return the existing record."""
    from jidou.database import get_session

    show = _make_show(tmdb_id=100)
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        response = TestClient(app).post(
            "/api/shows",
            json={"tmdb_id": 100, "title": "Test Show", "media_type": "tv"},
        )
        # 201 status because the route always returns 201; the idempotency
        # is at data level (returns existing record without re-inserting).
        assert response.status_code == 201
        assert response.json()["tmdb_id"] == 100
    finally:
        app.dependency_overrides.clear()


def test_create_show_handles_concurrent_insert_race() -> None:
    """POST /api/shows recovers from IntegrityError caused by a concurrent insert.

    Two requests for the same tmdb_id can both pass the select-then-insert
    guard simultaneously.  The second flush raises IntegrityError; the route
    must roll back, re-query, and return the row the first request created.
    """
    from sqlalchemy.exc import IntegrityError

    from jidou.database import get_session

    show = _make_show(tmdb_id=200)

    async def _race_session() -> AsyncMock:
        session = AsyncMock()
        # First execute: initial select sees no existing row
        miss_result = MagicMock()
        miss_result.scalar_one_or_none.return_value = None
        # Second execute: re-select after rollback finds the concurrently inserted row
        hit_result = MagicMock()
        hit_result.scalar_one_or_none.return_value = show
        session.execute = AsyncMock(side_effect=[miss_result, hit_result])
        session.add = MagicMock()
        session.flush = AsyncMock(side_effect=IntegrityError("", {}, Exception()))
        session.rollback = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _race_session
    try:
        response = TestClient(app).post(
            "/api/shows",
            json={"tmdb_id": 200, "title": "Race Show", "media_type": "tv"},
        )
        assert response.status_code == 201
        assert response.json()["tmdb_id"] == 200
    finally:
        app.dependency_overrides.clear()


def test_create_show_race_return_still_backfills_episode_group_map() -> None:
    """Bugbot-caught regression: the concurrent-insert race branch must call
    ensure_episode_group_map on the row it falls back to returning, same as
    the normal already-exists branch -- otherwise a show that only ever hits
    this race path can keep a null episode_group_map indefinitely.
    """
    from sqlalchemy.exc import IntegrityError

    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(tmdb_id=201)

    async def _race_session() -> AsyncMock:
        session = AsyncMock()
        miss_result = MagicMock()
        miss_result.scalar_one_or_none.return_value = None
        hit_result = MagicMock()
        hit_result.scalar_one_or_none.return_value = show
        session.execute = AsyncMock(side_effect=[miss_result, hit_result])
        session.add = MagicMock()
        session.flush = AsyncMock(side_effect=IntegrityError("", {}, Exception()))
        session.rollback = AsyncMock()
        yield session

    async def _fake_tmdb() -> AsyncMock:
        return _make_tmdb_mock()

    app.dependency_overrides[get_session] = _race_session
    app.dependency_overrides[get_tmdb] = _fake_tmdb
    try:
        with patch(
            "jidou.orchestrators.show_creation_orchestrator.TMDBOrchestrator"
        ) as mock_orch_cls:
            mock_orch = MagicMock()
            mock_orch.ensure_episode_group_map = AsyncMock()
            mock_orch_cls.return_value = mock_orch

            response = TestClient(app).post(
                "/api/shows",
                json={"tmdb_id": 201, "title": "Race Show", "media_type": "tv"},
            )
        assert response.status_code == 201
        mock_orch.ensure_episode_group_map.assert_awaited_once_with(show)
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# GET /api/shows/{show_id}
# ---------------------------------------------------------------------------


def test_get_show_returns_200_when_found() -> None:
    """GET /api/shows/{id} returns the show."""
    from jidou.database import get_session

    show = _make_show(id=1)
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        response = TestClient(app).get("/api/shows/1")
        assert response.status_code == 200
        assert response.json()["id"] == 1
    finally:
        app.dependency_overrides.clear()


def test_get_show_returns_404_when_not_found() -> None:
    """GET /api/shows/{id} returns 404 for an unknown ID."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).get("/api/shows/9999")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# GET /api/shows/{show_id}/images/posters
# ---------------------------------------------------------------------------


def test_list_show_posters_filters_to_english_and_textless() -> None:
    """Only iso_639_1 None/"en" posters are returned, most-voted first."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_images = AsyncMock(
        return_value={
            "posters": [
                {
                    "file_path": "/low-en.jpg",
                    "width": 500,
                    "height": 750,
                    "vote_average": 1.0,
                    "iso_639_1": "en",
                },
                {
                    "file_path": "/ja.jpg",
                    "width": 500,
                    "height": 750,
                    "vote_average": 9.0,
                    "iso_639_1": "ja",
                },
                {
                    "file_path": "/textless.jpg",
                    "width": 500,
                    "height": 750,
                    "vote_average": 5.0,
                    "iso_639_1": None,
                },
            ]
        }
    )

    app.dependency_overrides[get_session] = _session_override(single=show)
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        response = TestClient(app).get("/api/shows/1/images/posters")
        assert response.status_code == 200
        body = response.json()
        assert [p["file_path"] for p in body] == ["/textless.jpg", "/low-en.jpg"]
        tmdb_mock.get_images.assert_awaited_once_with(100, media_type="tv")
    finally:
        app.dependency_overrides.clear()


def test_list_show_posters_returns_404_when_show_not_found() -> None:
    """GET /api/shows/{id}/images/posters returns 404 for an unknown show."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    app.dependency_overrides[get_tmdb] = _make_tmdb_mock
    try:
        response = TestClient(app).get("/api/shows/9999/images/posters")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_list_show_posters_empty_when_no_matches() -> None:
    """No English/textless posters available returns an empty list, not an error."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_images = AsyncMock(
        return_value={"posters": [{"file_path": "/ja.jpg", "iso_639_1": "ja", "vote_average": 1.0}]}
    )

    app.dependency_overrides[get_session] = _session_override(single=show)
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        response = TestClient(app).get("/api/shows/1/images/posters")
        assert response.status_code == 200
        assert response.json() == []
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# GET /api/shows/{show_id}/images/backdrops
# ---------------------------------------------------------------------------


def test_list_show_backdrops_filters_to_english_and_textless() -> None:
    """Only iso_639_1 None/"en" backdrops are returned, most-voted first."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_images = AsyncMock(
        return_value={
            "backdrops": [
                {
                    "file_path": "/low-en.jpg",
                    "width": 1280,
                    "height": 720,
                    "vote_average": 1.0,
                    "iso_639_1": "en",
                },
                {
                    "file_path": "/ja.jpg",
                    "width": 1280,
                    "height": 720,
                    "vote_average": 9.0,
                    "iso_639_1": "ja",
                },
                {
                    "file_path": "/textless.jpg",
                    "width": 1280,
                    "height": 720,
                    "vote_average": 5.0,
                    "iso_639_1": None,
                },
            ]
        }
    )

    app.dependency_overrides[get_session] = _session_override(single=show)
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        response = TestClient(app).get("/api/shows/1/images/backdrops")
        assert response.status_code == 200
        body = response.json()
        assert [b["file_path"] for b in body] == ["/textless.jpg", "/low-en.jpg"]
        tmdb_mock.get_images.assert_awaited_once_with(100, media_type="tv")
    finally:
        app.dependency_overrides.clear()


def test_list_show_backdrops_returns_404_when_show_not_found() -> None:
    """GET /api/shows/{id}/images/backdrops returns 404 for an unknown show."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    app.dependency_overrides[get_tmdb] = _make_tmdb_mock
    try:
        response = TestClient(app).get("/api/shows/9999/images/backdrops")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_list_show_backdrops_empty_when_no_matches() -> None:
    """No English/textless backdrops available returns an empty list, not an error."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_images = AsyncMock(
        return_value={
            "backdrops": [{"file_path": "/ja.jpg", "iso_639_1": "ja", "vote_average": 1.0}]
        }
    )

    app.dependency_overrides[get_session] = _session_override(single=show)
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        response = TestClient(app).get("/api/shows/1/images/backdrops")
        assert response.status_code == 200
        assert response.json() == []
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# PUT /api/shows/{show_id}/paths
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# PATCH /api/shows/{show_id}
# ---------------------------------------------------------------------------


def test_patch_show_sets_content_type() -> None:
    """PATCH /api/shows/{id} updates content_type on the show object."""
    from jidou.database import get_session

    show = _make_show(id=1)
    show.content_type = None
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        response = TestClient(app).patch("/api/shows/1", json={"content_type": "anime"})
        assert response.status_code == 200
        assert show.content_type == "anime"
    finally:
        app.dependency_overrides.clear()


def test_patch_show_clears_content_type_with_null() -> None:
    """PATCH /api/shows/{id} with null clears content_type."""
    from jidou.database import get_session

    show = _make_show(id=1)
    show.content_type = "tv"
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        response = TestClient(app).patch("/api/shows/1", json={"content_type": None})
        assert response.status_code == 200
        assert show.content_type is None
    finally:
        app.dependency_overrides.clear()


def test_patch_show_returns_404_when_not_found() -> None:
    """PATCH /api/shows/{id} returns 404 for an unknown show."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).patch("/api/shows/9999", json={"content_type": "movie"})
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_patch_show_rejects_invalid_content_type() -> None:
    """PATCH /api/shows/{id} returns 422 for an invalid content_type value."""
    response = TestClient(app).patch("/api/shows/1", json={"content_type": "cartoon"})
    assert response.status_code == 422


def test_patch_show_sets_track_missing_episodes() -> None:
    """PATCH /api/shows/{id} toggles track_missing_episodes on the show object."""
    from jidou.database import get_session

    show = _make_show(id=1, track_missing_episodes=True)
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        response = TestClient(app).patch("/api/shows/1", json={"track_missing_episodes": False})
        assert response.status_code == 200
        assert show.track_missing_episodes is False
    finally:
        app.dependency_overrides.clear()


def test_patch_show_sets_list_and_detail_poster_overrides() -> None:
    """PATCH /api/shows/{id} independently persists list_poster_path/detail_poster_path."""
    from jidou.database import get_session

    show = _make_show(id=1)
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        response = TestClient(app).patch(
            "/api/shows/1",
            json={"list_poster_path": "/list.jpg", "detail_poster_path": "/detail.jpg"},
        )
        assert response.status_code == 200
        assert show.list_poster_path == "/list.jpg"
        assert show.detail_poster_path == "/detail.jpg"
    finally:
        app.dependency_overrides.clear()


def test_patch_show_sets_banner_path_override() -> None:
    """PATCH /api/shows/{id} persists banner_path."""
    from jidou.database import get_session

    show = _make_show(id=1)
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        response = TestClient(app).patch("/api/shows/1", json={"banner_path": "/banner.jpg"})
        assert response.status_code == 200
        assert show.banner_path == "/banner.jpg"
    finally:
        app.dependency_overrides.clear()


def test_patch_show_clears_banner_path_with_null() -> None:
    """PATCH /api/shows/{id} with null clears banner_path."""
    from jidou.database import get_session

    show = _make_show(id=1, banner_path="/banner.jpg")
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        response = TestClient(app).patch("/api/shows/1", json={"banner_path": None})
        assert response.status_code == 200
        assert show.banner_path is None
    finally:
        app.dependency_overrides.clear()


def test_update_paths_returns_updated_show() -> None:
    """PUT /api/shows/{id}/paths returns the show with updated local_path."""
    from jidou.database import get_session

    show = _make_show(id=1)
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        response = TestClient(app).put(
            "/api/shows/1/paths",
            json={"local_path": "/media/test"},
        )
        assert response.status_code == 200
        assert "id" in response.json()
    finally:
        app.dependency_overrides.clear()


def test_update_paths_returns_404_for_missing_show() -> None:
    """PUT /api/shows/{id}/paths returns 404 when the show doesn't exist."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).put(
            "/api/shows/9999/paths",
            json={"local_path": "/x"},
        )
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_update_paths_sets_local_path() -> None:
    """PUT /api/shows/{id}/paths updates local_path on the show object."""
    from jidou.database import get_session

    show = _make_show(id=1)
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        TestClient(app).put(
            "/api/shows/1/paths",
            json={"local_path": "/media/new"},
        )
        assert show.local_path == "/media/new"
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# DELETE /api/shows/{show_id}
# ---------------------------------------------------------------------------


def test_delete_show_returns_204() -> None:
    """DELETE /api/shows/{id} returns 204 No Content."""
    from jidou.database import get_session

    show = _make_show(id=1)
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        response = TestClient(app).delete("/api/shows/1")
        assert response.status_code == 204
    finally:
        app.dependency_overrides.clear()


def test_delete_show_returns_404_when_not_found() -> None:
    """DELETE /api/shows/{id} returns 404 for an unknown ID."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).delete("/api/shows/9999")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# GET /api/shows/{show_id}/episodes
# ---------------------------------------------------------------------------


def test_list_episodes_returns_episode_list() -> None:
    """GET /api/shows/{id}/episodes returns the show's episodes."""
    from jidou.database import get_session

    show = _make_show(id=1)
    episode = _make_episode(id=10, show_id=1)

    async def _two_query_session() -> AsyncMock:
        """First execute returns the show, second episodes, third backing files."""
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show

        ep_result = MagicMock()
        ep_result.scalars.return_value.all.return_value = [episode]

        files_result = MagicMock()
        files_result.all.return_value = []  # no backing files

        session.execute = AsyncMock(side_effect=[show_result, ep_result, files_result])
        session.flush = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _two_query_session
    try:
        response = TestClient(app).get("/api/shows/1/episodes")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["episode_number"] == 1
        assert body[0]["backing_files"] == []
    finally:
        app.dependency_overrides.clear()


def test_list_episodes_includes_overview() -> None:
    """GET /api/shows/{id}/episodes surfaces each episode's overview text."""
    from jidou.database import get_session

    show = _make_show(id=1)
    episode = _make_episode(id=10, show_id=1)
    episode.overview = "A pilot episode overview."

    async def _two_query_session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalars.return_value.all.return_value = [episode]
        files_result = MagicMock()
        files_result.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, ep_result, files_result])
        session.flush = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _two_query_session
    try:
        response = TestClient(app).get("/api/shows/1/episodes")
        assert response.status_code == 200
        body = response.json()
        assert body[0]["overview"] == "A pilot episode overview."
    finally:
        app.dependency_overrides.clear()


def test_list_episodes_tracked_filename_display_is_decoded() -> None:
    """tracked_filename_display shows a readable name; tracked_filename stays byte-exact.

    Regression test: AssignImportModal.tsx echoes tracked_filename back to
    assign-import verbatim for an exact DB match, so that field must never be
    decoded in place — only the separate _display field is safe to show.
    """
    from jidou.database import get_session
    from jidou.services.path_transport import encode_path_bytes

    show = _make_show(id=1)
    episode = _make_episode(id=10, show_id=1)
    episode.tracked_filename = encode_path_bytes("The Fianc\udce9.S01E01.mkv")
    episode.tracked_source = "import"
    episode.file_tracked = True

    async def _two_query_session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalars.return_value.all.return_value = [episode]
        files_result = MagicMock()
        files_result.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, ep_result, files_result])
        session.flush = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _two_query_session
    try:
        response = TestClient(app).get("/api/shows/1/episodes")
        assert response.status_code == 200
        body = response.json()[0]
        assert body["tracked_filename"] == "The Fianc%E9.S01E01.mkv"
        assert body["tracked_filename_display"] == "The Fiancé.S01E01.mkv"
    finally:
        app.dependency_overrides.clear()


def test_list_episodes_returns_404_for_missing_show() -> None:
    """GET /api/shows/{id}/episodes returns 404 when the show doesn't exist."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).get("/api/shows/9999/episodes")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# POST/DELETE /api/shows/{show_id}/episodes/{episode_id}/watched
# ---------------------------------------------------------------------------


def _two_query_session(show: MagicMock | None, episode: MagicMock | None) -> type[AsyncMock]:
    """Session override for routes that look up a show, then an episode."""

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = episode
        session.execute = AsyncMock(side_effect=[show_result, ep_result])
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        session.refresh = AsyncMock()
        yield session

    return _session  # type: ignore[return-value]


def test_set_episode_watched_returns_404_when_show_missing() -> None:
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _two_query_session(None, None)
    try:
        response = TestClient(app).post("/api/shows/9999/episodes/1/watched")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_set_episode_watched_returns_404_when_episode_missing() -> None:
    from jidou.database import get_session

    show = _make_show(id=1)
    app.dependency_overrides[get_session] = _two_query_session(show, None)
    try:
        response = TestClient(app).post("/api/shows/1/episodes/9999/watched")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_set_episode_watched_marks_episode() -> None:
    from jidou.database import get_session

    show = _make_show(id=1)
    ep = _make_episode(id=10, show_id=1)
    app.dependency_overrides[get_session] = _two_query_session(show, ep)
    try:
        response = TestClient(app).post("/api/shows/1/episodes/10/watched")
        assert response.status_code == 200
        assert ep.watched is True
        assert ep.watched_at is not None
        assert response.json()["watched"] is True
    finally:
        app.dependency_overrides.clear()


def test_clear_episode_watched_returns_404_when_show_missing() -> None:
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _two_query_session(None, None)
    try:
        response = TestClient(app).delete("/api/shows/9999/episodes/1/watched")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_clear_episode_watched_clears_episode() -> None:
    from datetime import UTC, datetime

    from jidou.database import get_session

    show = _make_show(id=1)
    ep = _make_episode(id=10, show_id=1)
    ep.watched = True
    ep.watched_at = datetime.now(UTC)
    app.dependency_overrides[get_session] = _two_query_session(show, ep)
    try:
        response = TestClient(app).delete("/api/shows/1/episodes/10/watched")
        assert response.status_code == 200
        assert ep.watched is False
        assert ep.watched_at is None
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# POST/DELETE /api/shows/{show_id}/episodes/watched (bulk)
# ---------------------------------------------------------------------------


def _bulk_watched_session(show: MagicMock | None, episodes: list[MagicMock]) -> type[AsyncMock]:
    """Session override for the bulk watched/unwatched routes."""

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalars.return_value.all.return_value = episodes
        session.execute = AsyncMock(side_effect=[show_result, ep_result])
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        yield session

    return _session  # type: ignore[return-value]


def test_bulk_set_episodes_watched_returns_404_when_show_missing() -> None:
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _bulk_watched_session(None, [])
    try:
        response = TestClient(app).post("/api/shows/9999/episodes/watched", json={})
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_bulk_set_episodes_watched_marks_every_episode() -> None:
    from jidou.database import get_session

    show = _make_show(id=1)
    episodes = [_make_episode(id=10, show_id=1), _make_episode(id=11, show_id=1)]
    app.dependency_overrides[get_session] = _bulk_watched_session(show, episodes)
    try:
        response = TestClient(app).post("/api/shows/1/episodes/watched", json={})
        assert response.status_code == 200
        assert all(ep.watched is True for ep in episodes)
        assert len(response.json()) == 2
    finally:
        app.dependency_overrides.clear()


def test_bulk_set_episodes_watched_scoped_to_season() -> None:
    """A season_number filter must be applied to the episode query, not just accepted."""
    from jidou.database import get_session

    show = _make_show(id=1)
    episodes = [_make_episode(id=10, show_id=1)]
    sessions: list[AsyncMock] = []

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalars.return_value.all.return_value = episodes
        session.execute = AsyncMock(side_effect=[show_result, ep_result])
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        sessions.append(session)
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/1/episodes/watched", json={"season_number": 2})
        assert response.status_code == 200
        assert episodes[0].watched is True

        ep_stmt = sessions[0].execute.await_args_list[1].args[0]
        compiled = str(ep_stmt.compile(compile_kwargs={"literal_binds": True}))
        assert "season_number" in compiled
        assert "= 2" in compiled
    finally:
        app.dependency_overrides.clear()


def test_bulk_clear_episodes_watched_clears_every_episode() -> None:
    from datetime import UTC, datetime

    from jidou.database import get_session

    show = _make_show(id=1)
    episodes = [_make_episode(id=10, show_id=1), _make_episode(id=11, show_id=1)]
    for ep in episodes:
        ep.watched = True
        ep.watched_at = datetime.now(UTC)
    app.dependency_overrides[get_session] = _bulk_watched_session(show, episodes)
    try:
        response = TestClient(app).request("DELETE", "/api/shows/1/episodes/watched", json={})
        assert response.status_code == 200
        assert all(ep.watched is False for ep in episodes)
        assert all(ep.watched_at is None for ep in episodes)
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# GET /api/shows/tmdb/trending  (TMDB proxy — no DB session needed)
# ---------------------------------------------------------------------------


def test_get_trending_proxies_tmdb() -> None:
    """GET /api/shows/tmdb/trending returns TMDB response."""
    with patch("jidou.api.dependencies._tmdb") as mock_tmdb:
        mock_tmdb.get_trending = AsyncMock(return_value={"results": []})
        response = TestClient(app).get("/api/shows/tmdb/trending?media_type=tv&time_window=day")
    assert response.status_code == 200
    assert "results" in response.json()


def test_tmdb_search_proxies_tmdb() -> None:
    """GET /api/shows/tmdb/search returns TMDB search results."""
    with patch("jidou.api.dependencies._tmdb") as mock_tmdb:
        mock_tmdb.search = AsyncMock(return_value={"results": [{"title": "Stuff"}]})
        response = TestClient(app).get("/api/shows/tmdb/search?query=stuff")
    assert response.status_code == 200
    assert response.json()["results"][0]["title"] == "Stuff"


def test_tmdb_literal_routes_not_captured_by_tmdb_id_route() -> None:
    """/tmdb/search and /tmdb/trending must not be routed to /tmdb/{tmdb_id}."""
    with patch("jidou.api.dependencies._tmdb") as mock_tmdb:
        mock_tmdb.search = AsyncMock(return_value={"results": []})
        mock_tmdb.get_trending = AsyncMock(return_value={"results": []})
        mock_tmdb.get_details = AsyncMock(return_value={})
        client = TestClient(app)
        assert client.get("/api/shows/tmdb/search?query=ab").status_code == 200
        assert client.get("/api/shows/tmdb/trending").status_code == 200
    mock_tmdb.get_details.assert_not_called()


def test_search_local_shows_returns_ranked_hits() -> None:
    """GET /api/shows/search serialises local search hits (not a TMDB proxy)."""
    from jidou.database import get_session
    from jidou.services.show_search import ShowSearchHit

    hit = ShowSearchHit(
        id=7,
        tmdb_id=700,
        title="Example Show",
        media_type="tv",
        content_type="anime",
        local_path="/media/anime/Example Show (2019)",
        sys_name="Example Show",
        poster_path=None,
        release_date="2019-04-01",
        matched_on="path",
    )

    async def _session() -> object:
        yield MagicMock()

    app.dependency_overrides[get_session] = _session
    try:
        with patch(
            "jidou.api.routes.shows.search_local_shows", AsyncMock(return_value=[hit])
        ) as mock_search:
            response = TestClient(app).get("/api/shows/search?query=example&limit=5")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    body = response.json()
    assert body[0]["id"] == 7
    assert body[0]["local_path"] == "/media/anime/Example Show (2019)"
    assert body[0]["matched_on"] == "path"
    assert mock_search.await_args.args[1] == "example"
    assert mock_search.await_args.kwargs == {"limit": 5}


def test_search_local_shows_validates_query_and_limit() -> None:
    """query needs >= 2 chars; limit is bounded to 1..100."""
    client = TestClient(app)
    assert client.get("/api/shows/search?query=a").status_code == 422
    assert client.get("/api/shows/search").status_code == 422
    assert client.get("/api/shows/search?query=ab&limit=0").status_code == 422
    assert client.get("/api/shows/search?query=ab&limit=101").status_code == 422


# ---------------------------------------------------------------------------
# GET /api/shows/tmdb/{tmdb_id}  (TMDB detail proxy)
# ---------------------------------------------------------------------------


def test_get_tmdb_details_proxies_tmdb_service() -> None:
    """GET /api/shows/tmdb/{id} returns raw TMDB detail for the given TMDB ID.

    Regression: the old GET /shows/{tmdb_id} proxy was removed when the router
    switched to DB primary keys. This new endpoint preserves that capability
    under an unambiguous path so clients can still fetch TMDB metadata without
    first storing the show in the database.
    """
    detail_payload = {"id": 12345, "name": "Some Show", "overview": "Great show."}
    with patch("jidou.api.dependencies._tmdb") as mock_tmdb:
        mock_tmdb.get_details = AsyncMock(return_value=detail_payload)
        response = TestClient(app).get("/api/shows/tmdb/12345?media_type=tv")
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == 12345
    assert body["name"] == "Some Show"


def test_get_tmdb_details_returns_404_for_unknown_id() -> None:
    """GET /api/shows/tmdb/{id} surfaces a TMDB 404 as a 404 with a clear detail.

    Used by the file-resolution search modal's "search by TMDB ID" mode: an
    invalid/mistyped ID should read as "not found", not a 500.
    """
    import httpx2 as httpx

    request = httpx.Request("GET", "https://api.themoviedb.org/3/tv/999999999")
    not_found = httpx.Response(404, request=request, json={"status_message": "not found"})
    with patch("jidou.api.dependencies._tmdb") as mock_tmdb:
        mock_tmdb.get_details = AsyncMock(
            side_effect=httpx.HTTPStatusError("404", request=request, response=not_found)
        )
        response = TestClient(app).get("/api/shows/tmdb/999999999?media_type=tv")
    assert response.status_code == 404
    assert "999999999" in response.json()["detail"]


# ---------------------------------------------------------------------------
# PUT /api/shows/{show_id}/aliases
# ---------------------------------------------------------------------------


def test_update_aliases_returns_updated_show() -> None:
    """PUT /api/shows/{id}/aliases normalises and stores aliases."""
    from jidou.database import get_session

    show = _make_show(id=1)
    show.aliases = None
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        response = TestClient(app).put(
            "/api/shows/1/aliases",
            json={"aliases": ["  Alias One  ", "Alias Two", "alias two"]},
        )
        assert response.status_code == 200
        # duplicates are deduplicated; values are lowercased
        assert show.aliases == ["alias one", "alias two"]
    finally:
        app.dependency_overrides.clear()


def test_update_aliases_returns_404_for_missing_show() -> None:
    """PUT /api/shows/{id}/aliases returns 404 when the show doesn't exist."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).put("/api/shows/9999/aliases", json={"aliases": []})
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# PUT /api/shows/{show_id}/season-aliases
# ---------------------------------------------------------------------------


def test_update_season_aliases_replaces_map() -> None:
    """PUT /api/shows/{id}/season-aliases stores sanitized names and returns them."""
    from jidou.database import get_session

    show = _make_show(id=1)
    show.season_aliases = {"old arc": 3}
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        response = TestClient(app).put(
            "/api/shows/1/season-aliases",
            json={"season_aliases": {"  Example Arc-hen ": 2}},
        )
        assert response.status_code == 200
        assert show.season_aliases == {"example arc-hen": 2}
        assert response.json()["season_aliases"] == {"example arc-hen": 2}
    finally:
        app.dependency_overrides.clear()


def test_update_season_aliases_empty_map_stores_none() -> None:
    """An empty map clears the column to NULL."""
    from jidou.database import get_session

    show = _make_show(id=1)
    show.season_aliases = {"old arc": 3}
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        response = TestClient(app).put("/api/shows/1/season-aliases", json={"season_aliases": {}})
        assert response.status_code == 200
        assert show.season_aliases is None
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "body",
    [
        {"season_aliases": {"arc": -1}},
        {"season_aliases": {"arc": 1000}},
        {"season_aliases": {"   ": 2}},
        {"season_aliases": {"x" * 501: 2}},
    ],
)
def test_update_season_aliases_rejects_invalid_entries(body: dict[str, object]) -> None:
    """Out-of-range seasons and blank or overlong names are a 422."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=_make_show(id=1))
    try:
        response = TestClient(app).put("/api/shows/1/season-aliases", json=body)
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_update_season_aliases_returns_404_for_missing_show() -> None:
    """PUT /api/shows/{id}/season-aliases returns 404 when the show doesn't exist."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).put(
            "/api/shows/9999/season-aliases", json={"season_aliases": {}}
        )
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# POST /api/shows/{show_id}/rematch
# ---------------------------------------------------------------------------

_TMDB_DETAIL = {
    "name": "Correct Show",
    "overview": "Right one",
    "poster_path": None,
    "backdrop_path": None,
    "vote_average": 8.0,
    "vote_count": 100,
    "first_air_date": "2020-01-01",
    "original_language": "en",
    "genres": [],
    "origin_country": ["JP"],
    "last_air_date": None,
    "last_episode_to_air": None,
    "next_episode_to_air": None,
    "homepage": None,
    "status": "Ended",
    "in_production": False,
    "number_of_seasons": 1,
    "number_of_episodes": 12,
    "networks": [],
    "type": "Scripted",
    "episode_run_time": [24],
    "tagline": "A great show",
}


def _rematch_session(
    show: MagicMock,
    conflict: MagicMock | None = None,
    tracked_episodes: list[MagicMock] | None = None,
    new_episodes: list[MagicMock] | None = None,
    orphaned_files: list[MagicMock] | None = None,
    preserve_tracking: bool = True,
    media_type: str = "tv",
) -> type[AsyncMock]:
    """Return a session override for rematch tests.

    Execute call order varies by rematch type:

    TV + preserve_tracking=True (default):
      1. show lookup
      2. conflict check
      3. tracked-episodes snapshot (Phase 1)
      4. episode bulk-delete
      5. orphan dedup-delete (always runs for TV)
      6. new-episodes query (Phase 2)
      7. orphaned-files query (Phase 3)

    TV + preserve_tracking=False:
      1. show lookup
      2. conflict check
      3. episode bulk-delete
      4. orphan dedup-delete (clean-slate clears prior DQ rows)

    Movie:
      1. show lookup
      2. conflict check
      3. episode bulk-delete
      4. orphan dedup-delete (unconditional for all media types)

    Unused entries at the end of the side_effect list are harmless.
    """

    async def _mock() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        conflict_result = MagicMock()
        conflict_result.scalar_one_or_none.return_value = conflict
        delete_result = MagicMock()
        dedup_delete_result = MagicMock()

        if media_type == "movie":
            side_effects = [show_result, conflict_result, delete_result, dedup_delete_result]
        elif preserve_tracking:
            tracked_result = MagicMock()
            tracked_scalars = MagicMock()
            tracked_scalars.all.return_value = tracked_episodes or []
            tracked_result.scalars.return_value = tracked_scalars
            new_eps_result = MagicMock()
            new_eps_scalars = MagicMock()
            new_eps_scalars.all.return_value = new_episodes or []
            new_eps_result.scalars.return_value = new_eps_scalars
            orphan_result = MagicMock()
            orphan_scalars = MagicMock()
            orphan_scalars.all.return_value = orphaned_files or []
            orphan_result.scalars.return_value = orphan_scalars
            side_effects = [
                show_result,
                conflict_result,
                tracked_result,
                delete_result,
                dedup_delete_result,
                new_eps_result,
                orphan_result,
            ]
        else:
            # TV + preserve_tracking=False: clean-slate still runs the dedup delete
            side_effects = [show_result, conflict_result, delete_result, dedup_delete_result]

        session.execute = AsyncMock(side_effect=side_effects)
        session.flush = AsyncMock()
        session.add = MagicMock()  # session.add is synchronous in SQLAlchemy
        yield session

    return _mock  # type: ignore[return-value]


def test_rematch_show_returns_200_on_success() -> None:
    """POST /{id}/rematch replaces metadata and syncs episodes; returns 200."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value=_TMDB_DETAIL)

    app.dependency_overrides[get_session] = _rematch_session(show)
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with patch("jidou.orchestrators.show_rematch_orchestrator.TMDBOrchestrator") as mock_orch:
            mock_orch.return_value.sync_show_episodes = AsyncMock()
            response = TestClient(app).post(
                "/api/shows/1/rematch", json={"tmdb_id": 200, "media_type": "tv"}
            )
        assert response.status_code == 200
        assert response.json()["id"] == 1
    finally:
        app.dependency_overrides.clear()


def test_rematch_invalid_media_type_is_422() -> None:
    """POST /{id}/rematch rejects an unknown media_type at validation (was a 502)."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)
    tmdb_mock = _make_tmdb_mock()

    app.dependency_overrides[get_session] = _rematch_session(show)
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        response = TestClient(app).post(
            "/api/shows/1/rematch", json={"tmdb_id": 200, "media_type": "person"}
        )
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"][-1] == "media_type"
        tmdb_mock.get_details.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_rematch_show_uses_payload_media_type() -> None:
    """POST /{id}/rematch passes media_type from the payload to get_details."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value=_TMDB_DETAIL)

    app.dependency_overrides[get_session] = _rematch_session(show)
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        # movie path skips sync_show_episodes; no TMDBOrchestrator patch needed
        TestClient(app).post("/api/shows/1/rematch", json={"tmdb_id": 200, "media_type": "movie"})
        tmdb_mock.get_details.assert_awaited_once_with(200, media_type="movie")
    finally:
        app.dependency_overrides.clear()


def test_rematch_show_movie_applies_movie_fields() -> None:
    """POST /{id}/rematch for a movie uses data['title'] and data['release_date']."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)
    movie_data = {
        "title": "My Movie",  # movies use 'title', not 'name'
        "release_date": "2022-06-01",  # movies use 'release_date', not 'first_air_date'
        "overview": "A film",
        "poster_path": None,
        "backdrop_path": None,
        "vote_average": 7.5,
        "vote_count": 200,
        "original_language": "en",
        "genres": [],
        "runtime": 120,
        "tagline": "A tagline",
        "status": "Released",
        "networks": [],
    }
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value=movie_data)

    app.dependency_overrides[get_session] = _rematch_session(show)
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        response = TestClient(app).post(
            "/api/shows/1/rematch", json={"tmdb_id": 300, "media_type": "movie"}
        )
        assert response.status_code == 200
        body = response.json()
        assert body["title"] == "My Movie"
        assert body["media_type"] == "movie"
        assert body["release_date"] == "2022-06-01"
    finally:
        app.dependency_overrides.clear()


def test_rematch_show_returns_404_when_show_not_found() -> None:
    """POST /{id}/rematch returns 404 when the show does not exist."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).post("/api/shows/9999/rematch", json={"tmdb_id": 200})
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_rematch_show_returns_409_on_tmdb_id_conflict() -> None:
    """POST /{id}/rematch returns 409 when the target TMDB ID is already tracked."""
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)
    conflict = _make_show(id=2, tmdb_id=200, title="Other Show")
    app.dependency_overrides[get_session] = _rematch_session(show, conflict=conflict)
    try:
        response = TestClient(app).post("/api/shows/1/rematch", json={"tmdb_id": 200})
        assert response.status_code == 409
        assert "Other Show" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_rematch_show_returns_502_when_tmdb_fetch_fails() -> None:
    """POST /{id}/rematch returns 502 when TMDB details cannot be fetched."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(side_effect=Exception("TMDB unavailable"))

    app.dependency_overrides[get_session] = _rematch_session(show)
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        response = TestClient(app).post("/api/shows/1/rematch", json={"tmdb_id": 200})
        assert response.status_code == 502
    finally:
        app.dependency_overrides.clear()


def test_rematch_show_returns_502_when_episode_sync_fails() -> None:
    """POST /{id}/rematch returns 502 when episode sync raises; transaction rolls back."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value=_TMDB_DETAIL)

    app.dependency_overrides[get_session] = _rematch_session(show)
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with patch("jidou.orchestrators.show_rematch_orchestrator.TMDBOrchestrator") as mock_orch:
            mock_orch.return_value.sync_show_episodes = AsyncMock(
                side_effect=Exception("Sync failed")
            )
            response = TestClient(app).post("/api/shows/1/rematch", json={"tmdb_id": 200})
        assert response.status_code == 502
        assert "sync" in response.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()


def test_rematch_show_migrates_tracking_to_new_episodes() -> None:
    """Tracking state is restored on new episodes that share the same S/E key."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)

    old_ep = _make_episode(id=10, show_id=1)
    old_ep.season_number = 1
    old_ep.episode_number = 3
    old_ep.file_tracked = True
    old_ep.tracked_filename = "/media/show.s01e03.mkv"
    old_ep.tracked_source = "match"
    old_ep.file_tracked_at = None

    new_ep = _make_episode(id=50, show_id=1)
    new_ep.season_number = 1
    new_ep.episode_number = 3
    new_ep.file_tracked = False
    new_ep.tracked_filename = None
    new_ep.tracked_source = None

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value=_TMDB_DETAIL)

    app.dependency_overrides[get_session] = _rematch_session(
        show,
        tracked_episodes=[old_ep],
        new_episodes=[new_ep],
    )
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with patch("jidou.orchestrators.show_rematch_orchestrator.TMDBOrchestrator") as mock_orch:
            mock_orch.return_value.sync_show_episodes = AsyncMock()
            response = TestClient(app).post(
                "/api/shows/1/rematch", json={"tmdb_id": 200, "media_type": "tv"}
            )
        assert response.status_code == 200
        assert new_ep.file_tracked is True
        assert new_ep.tracked_filename == "/media/show.s01e03.mkv"
        assert new_ep.tracked_source == "match"
    finally:
        app.dependency_overrides.clear()


def test_rematch_show_relinks_orphaned_downloaded_files() -> None:
    """DownloadedFiles with episode_id=NULL are re-linked to the matching new episode."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.models.downloaded_file import DownloadedFile

    show = _make_show(id=1, tmdb_id=100)
    new_ep = _make_episode(id=50, show_id=1)
    new_ep.season_number = 2
    new_ep.episode_number = 1
    new_ep.file_tracked = False

    orphan = MagicMock(spec=DownloadedFile)
    orphan.show_id = 1
    orphan.episode_id = None
    orphan.parsed_season = 2
    orphan.parsed_episode = 1

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value=_TMDB_DETAIL)

    app.dependency_overrides[get_session] = _rematch_session(
        show,
        new_episodes=[new_ep],
        orphaned_files=[orphan],
    )
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with patch("jidou.orchestrators.show_rematch_orchestrator.TMDBOrchestrator") as mock_orch:
            mock_orch.return_value.sync_show_episodes = AsyncMock()
            response = TestClient(app).post(
                "/api/shows/1/rematch", json={"tmdb_id": 200, "media_type": "tv"}
            )
        assert response.status_code == 200
        assert orphan.episode_id == 50
    finally:
        app.dependency_overrides.clear()


def test_rematch_show_logs_warning_for_unrecoverable_episodes(caplog: object) -> None:
    """A warning is logged when a tracked episode has no matching S/E in the new entry."""

    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)

    old_ep = _make_episode(id=10, show_id=1)
    old_ep.season_number = 3
    old_ep.episode_number = 7
    old_ep.file_tracked = True
    old_ep.tracked_filename = "/media/show.s03e07.mkv"
    old_ep.tracked_source = "import"
    old_ep.file_tracked_at = None

    # New episode list has no S03E07
    new_ep = _make_episode(id=50, show_id=1)
    new_ep.season_number = 1
    new_ep.episode_number = 1
    new_ep.file_tracked = False

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value=_TMDB_DETAIL)

    app.dependency_overrides[get_session] = _rematch_session(
        show,
        tracked_episodes=[old_ep],
        new_episodes=[new_ep],
    )
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with patch("jidou.orchestrators.show_rematch_orchestrator.TMDBOrchestrator") as mock_orch:
            mock_orch.return_value.sync_show_episodes = AsyncMock()
            with patch("jidou.orchestrators.show_rematch_orchestrator.logger") as mock_logger:
                response = TestClient(app).post(
                    "/api/shows/1/rematch", json={"tmdb_id": 200, "media_type": "tv"}
                )
                warning_calls = [
                    call
                    for call in mock_logger.warning.call_args_list
                    if "Unrecoverable" in str(call)
                ]
        assert response.status_code == 200
        assert len(warning_calls) == 1
    finally:
        app.dependency_overrides.clear()


def test_rematch_show_preserve_tracking_false_skips_migration() -> None:
    """When preserve_tracking=False, no snapshot or migration queries are issued."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value=_TMDB_DETAIL)

    app.dependency_overrides[get_session] = _rematch_session(
        show, preserve_tracking=False, media_type="tv"
    )
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with patch("jidou.orchestrators.show_rematch_orchestrator.TMDBOrchestrator") as mock_orch:
            mock_orch.return_value.sync_show_episodes = AsyncMock()
            response = TestClient(app).post(
                "/api/shows/1/rematch",
                json={"tmdb_id": 200, "media_type": "tv", "preserve_tracking": False},
            )
        assert response.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_rematch_show_preserve_tracking_false_purges_orphan_rows() -> None:
    """preserve_tracking=False still issues the orphan dedup delete so the DQ tab is cleared."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value=_TMDB_DETAIL)

    captured: list[AsyncMock] = []
    base_session = _rematch_session(show, preserve_tracking=False, media_type="tv")

    async def _capturing():
        async for s in base_session():
            captured.append(s)
            yield s

    app.dependency_overrides[get_session] = _capturing
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with patch("jidou.orchestrators.show_rematch_orchestrator.TMDBOrchestrator") as mock_orch:
            mock_orch.return_value.sync_show_episodes = AsyncMock()
            response = TestClient(app).post(
                "/api/shows/1/rematch",
                json={"tmdb_id": 200, "media_type": "tv", "preserve_tracking": False},
            )
        assert response.status_code == 200
        # 4 execute calls: show lookup, conflict check, episode delete, orphan dedup delete
        assert captured[0].execute.call_count == 4
    finally:
        app.dependency_overrides.clear()


def test_rematch_show_movie_skips_tracking_phases() -> None:
    """Movie rematch skips Phase 1/2/3 entirely — no tracked-episode queries."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100, media_type="movie")
    movie_data = {
        "title": "Great Film",
        "release_date": "2023-03-01",
        "overview": None,
        "poster_path": None,
        "backdrop_path": None,
        "vote_average": 7.0,
        "vote_count": 50,
        "original_language": "en",
        "genres": [],
        "runtime": 90,
        "tagline": None,
        "status": "Released",
        "networks": [],
    }
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value=movie_data)

    app.dependency_overrides[get_session] = _rematch_session(show, media_type="movie")
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        response = TestClient(app).post(
            "/api/shows/1/rematch", json={"tmdb_id": 200, "media_type": "movie"}
        )
        assert response.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_rematch_show_movie_purges_orphan_rows() -> None:
    """Movie rematch still purges stale orphan rows even though it has no episodes."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100, media_type="movie")
    movie_data = {
        "title": "Great Film",
        "release_date": "2023-03-01",
        "overview": None,
        "poster_path": None,
        "backdrop_path": None,
        "vote_average": 7.0,
        "vote_count": 50,
        "original_language": "en",
        "genres": [],
        "runtime": 90,
        "tagline": None,
        "status": "Released",
        "networks": [],
    }
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value=movie_data)

    captured: list[AsyncMock] = []
    base_session = _rematch_session(show, media_type="movie")

    async def _capturing():
        async for s in base_session():
            captured.append(s)
            yield s

    app.dependency_overrides[get_session] = _capturing
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        response = TestClient(app).post(
            "/api/shows/1/rematch", json={"tmdb_id": 200, "media_type": "movie"}
        )
        assert response.status_code == 200
        # 4 execute calls: show lookup, conflict check, episode delete, orphan dedup delete
        assert captured[0].execute.call_count == 4
    finally:
        app.dependency_overrides.clear()


def test_rematch_creates_orphan_record_for_unresolvable_import() -> None:
    """An import-sourced tracked episode with no matching new S/E is persisted as an orphan."""
    from unittest.mock import patch as _patch

    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.models.orphan import OrphanedTrackingRecord

    show = _make_show(id=1, tmdb_id=100)

    old_ep = _make_episode(id=10, show_id=1)
    old_ep.season_number = 5
    old_ep.episode_number = 2
    old_ep.file_tracked = True
    old_ep.tracked_filename = "/media/show.s05e02.mkv"
    old_ep.tracked_source = "import"
    old_ep.file_tracked_at = None

    # New episodes have no S05E02
    new_ep = _make_episode(id=50, show_id=1)
    new_ep.season_number = 1
    new_ep.episode_number = 1
    new_ep.file_tracked = False

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value=_TMDB_DETAIL)

    added_objects: list[object] = []

    app.dependency_overrides[get_session] = _rematch_session(
        show,
        tracked_episodes=[old_ep],
        new_episodes=[new_ep],
    )
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with _patch("jidou.orchestrators.show_rematch_orchestrator.TMDBOrchestrator") as mock_orch:
            mock_orch.return_value.sync_show_episodes = AsyncMock()
            # Intercept session.add to capture OrphanedTrackingRecord instances.
            original_session_override = app.dependency_overrides[get_session]

            async def _capturing_session() -> AsyncMock:  # type: ignore[return]
                async for session in original_session_override():
                    real_add = session.add

                    def _add(obj: object, _orig: object = real_add) -> None:
                        added_objects.append(obj)
                        return _orig(obj)  # type: ignore[call-arg]

                    session.add = _add
                    yield session

            app.dependency_overrides[get_session] = _capturing_session
            response = TestClient(app).post(
                "/api/shows/1/rematch", json={"tmdb_id": 200, "media_type": "tv"}
            )
        assert response.status_code == 200
        orphans_created = [o for o in added_objects if isinstance(o, OrphanedTrackingRecord)]
        assert len(orphans_created) == 1
        assert orphans_created[0].old_season_number == 5
        assert orphans_created[0].old_episode_number == 2
        assert orphans_created[0].tracked_source == "import"
        assert orphans_created[0].downloaded_file_id is None
    finally:
        app.dependency_overrides.clear()


def test_rematch_creates_orphan_record_for_unresolvable_downloaded_file() -> None:
    """A downloaded file that cannot be re-linked to a new episode is persisted as an orphan."""
    from unittest.mock import patch as _patch

    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.models.downloaded_file import DownloadedFile
    from jidou.models.orphan import OrphanedTrackingRecord

    show = _make_show(id=1, tmdb_id=100)

    # Orphaned file whose parsed S/E (S02E03) doesn't appear in new episode list
    orphaned_file = MagicMock(spec=DownloadedFile)
    orphaned_file.id = 77
    orphaned_file.show_id = 1
    orphaned_file.episode_id = None
    orphaned_file.parsed_season = 2
    orphaned_file.parsed_episode = 3
    orphaned_file.local_path = None  # must pin to avoid truthy MagicMock
    orphaned_file.original_filename = "show.s02e03.mkv"

    # New episodes: S01E01 only — no S02E03
    new_ep = _make_episode(id=50, show_id=1)
    new_ep.season_number = 1
    new_ep.episode_number = 1
    new_ep.file_tracked = False

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value=_TMDB_DETAIL)

    added_objects: list[object] = []

    app.dependency_overrides[get_session] = _rematch_session(
        show,
        new_episodes=[new_ep],
        orphaned_files=[orphaned_file],
    )
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with _patch("jidou.orchestrators.show_rematch_orchestrator.TMDBOrchestrator") as mock_orch:
            mock_orch.return_value.sync_show_episodes = AsyncMock()
            original_session_override = app.dependency_overrides[get_session]

            async def _capturing_session() -> AsyncMock:  # type: ignore[return]
                async for session in original_session_override():
                    real_add = session.add

                    def _add(obj: object, _orig: object = real_add) -> None:
                        added_objects.append(obj)
                        return _orig(obj)  # type: ignore[call-arg]

                    session.add = _add
                    yield session

            app.dependency_overrides[get_session] = _capturing_session
            response = TestClient(app).post(
                "/api/shows/1/rematch", json={"tmdb_id": 200, "media_type": "tv"}
            )
        assert response.status_code == 200
        orphans_created = [o for o in added_objects if isinstance(o, OrphanedTrackingRecord)]
        assert len(orphans_created) == 1
        assert orphans_created[0].old_season_number == 2
        assert orphans_created[0].old_episode_number == 3
        assert orphans_created[0].tracked_source == "match"
        assert orphans_created[0].downloaded_file_id == 77
        # Phase 3 uses local_path or original_filename, matching what PATCH /files writes
        assert orphans_created[0].tracked_filename == "show.s02e03.mkv"
    finally:
        app.dependency_overrides.clear()


def test_rematch_phase3_orphan_uses_local_path_when_set() -> None:
    """Phase 3 stores local_path in tracked_filename when the file has a local path."""
    from unittest.mock import patch as _patch

    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.models.downloaded_file import DownloadedFile
    from jidou.models.orphan import OrphanedTrackingRecord

    show = _make_show(id=1, tmdb_id=100)

    orphaned_file = MagicMock(spec=DownloadedFile)
    orphaned_file.id = 77
    orphaned_file.show_id = 1
    orphaned_file.episode_id = None
    orphaned_file.parsed_season = 2
    orphaned_file.parsed_episode = 3
    orphaned_file.local_path = "/media/library/show.s02e03.mkv"
    orphaned_file.original_filename = "show.s02e03.mkv"

    new_ep = _make_episode(id=50, show_id=1)
    new_ep.season_number = 1
    new_ep.episode_number = 1
    new_ep.file_tracked = False

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value=_TMDB_DETAIL)

    added_objects: list[object] = []

    app.dependency_overrides[get_session] = _rematch_session(
        show, new_episodes=[new_ep], orphaned_files=[orphaned_file]
    )
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with _patch("jidou.orchestrators.show_rematch_orchestrator.TMDBOrchestrator") as mock_orch:
            mock_orch.return_value.sync_show_episodes = AsyncMock()
            original_session_override = app.dependency_overrides[get_session]

            async def _capturing_session() -> AsyncMock:  # type: ignore[return]
                async for session in original_session_override():
                    real_add = session.add

                    def _add(obj: object, _orig: object = real_add) -> None:
                        added_objects.append(obj)
                        return _orig(obj)  # type: ignore[call-arg]

                    session.add = _add
                    yield session

            app.dependency_overrides[get_session] = _capturing_session
            response = TestClient(app).post(
                "/api/shows/1/rematch", json={"tmdb_id": 200, "media_type": "tv"}
            )
        assert response.status_code == 200
        orphans_created = [o for o in added_objects if isinstance(o, OrphanedTrackingRecord)]
        assert len(orphans_created) == 1
        assert orphans_created[0].tracked_filename == "/media/library/show.s02e03.mkv"
    finally:
        app.dependency_overrides.clear()


def test_rematch_creates_orphan_for_match_source_not_found_by_file_query() -> None:
    """A match-sourced tracked episode with no parseable file is still persisted as an orphan.

    Phase 3 only finds DownloadedFile rows with non-NULL parsed_season/episode.
    A file with NULL parsed_season won't appear in the orphan_stmt query.
    The unrecoverable_keys loop must catch and persist these match-sourced entries.
    """
    from unittest.mock import patch as _patch

    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.models.orphan import OrphanedTrackingRecord

    show = _make_show(id=1, tmdb_id=100)

    # A match-sourced tracked episode — the file has no parseable S/E numbers
    old_ep = _make_episode(id=10, show_id=1)
    old_ep.season_number = 5
    old_ep.episode_number = 2
    old_ep.file_tracked = True
    old_ep.tracked_filename = "/media/show.weird_name.mkv"
    old_ep.tracked_source = "match"
    old_ep.file_tracked_at = None

    # New episodes have no S05E02
    new_ep = _make_episode(id=50, show_id=1)
    new_ep.season_number = 1
    new_ep.episode_number = 1
    new_ep.file_tracked = False

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(return_value=_TMDB_DETAIL)

    added_objects: list[object] = []

    # orphaned_files=[] simulates the file not appearing in the Phase 3 query
    # (e.g., parsed_season=NULL so it's excluded by the orphan_stmt WHERE clause)
    app.dependency_overrides[get_session] = _rematch_session(
        show,
        tracked_episodes=[old_ep],
        new_episodes=[new_ep],
        orphaned_files=[],
    )
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with _patch("jidou.orchestrators.show_rematch_orchestrator.TMDBOrchestrator") as mock_orch:
            mock_orch.return_value.sync_show_episodes = AsyncMock()
            original_session_override = app.dependency_overrides[get_session]

            async def _capturing_session() -> AsyncMock:  # type: ignore[return]
                async for session in original_session_override():
                    real_add = session.add

                    def _add(obj: object, _orig: object = real_add) -> None:
                        added_objects.append(obj)
                        return _orig(obj)  # type: ignore[call-arg]

                    session.add = _add
                    yield session

            app.dependency_overrides[get_session] = _capturing_session
            response = TestClient(app).post(
                "/api/shows/1/rematch", json={"tmdb_id": 200, "media_type": "tv"}
            )
        assert response.status_code == 200
        orphans_created = [o for o in added_objects if isinstance(o, OrphanedTrackingRecord)]
        assert len(orphans_created) == 1
        assert orphans_created[0].old_season_number == 5
        assert orphans_created[0].old_episode_number == 2
        assert orphans_created[0].tracked_source == "match"
        assert orphans_created[0].downloaded_file_id is None
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# POST /api/shows/{show_id}/sync-episodes
# ---------------------------------------------------------------------------


def test_sync_episodes_returns_updated_episode_list() -> None:
    """POST /{id}/sync-episodes returns the refreshed episode list."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1)
    episode = _make_episode(id=10, show_id=1)

    async def _sync_session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalars.return_value.all.return_value = [episode]
        session.execute = AsyncMock(side_effect=[show_result, ep_result])
        yield session

    tmdb_mock = _make_tmdb_mock()
    app.dependency_overrides[get_session] = _sync_session
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with patch("jidou.orchestrators.tmdb_orchestrator.TMDBOrchestrator") as mock_orch:
            mock_orch.return_value.sync_show_episodes = AsyncMock()
            response = TestClient(app).post("/api/shows/1/sync-episodes")
        assert response.status_code == 200
        assert isinstance(response.json(), list)
        assert len(response.json()) == 1
    finally:
        app.dependency_overrides.clear()


def test_sync_episodes_bypasses_tmdb_cache() -> None:
    """POST /{id}/sync-episodes forces a live TMDB fetch (regression: a stale
    cached season response hid a newly populated season until Redis was
    flushed by hand)."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1)

    async def _sync_session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalars.return_value.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, ep_result])
        yield session

    app.dependency_overrides[get_session] = _sync_session
    app.dependency_overrides[get_tmdb] = _make_tmdb_mock
    try:
        with patch("jidou.orchestrators.tmdb_orchestrator.TMDBOrchestrator") as mock_orch:
            mock_orch.return_value.sync_show_episodes = AsyncMock()
            response = TestClient(app).post("/api/shows/1/sync-episodes")
        assert response.status_code == 200
        mock_orch.return_value.sync_show_episodes.assert_awaited_once_with(show, bypass_cache=True)
    finally:
        app.dependency_overrides.clear()


def test_sync_episodes_returns_404_when_show_not_found() -> None:
    """POST /{id}/sync-episodes returns 404 when show doesn't exist."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).post("/api/shows/9999/sync-episodes")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# GET /api/shows/{show_id}/episode-groups
# POST /api/shows/{show_id}/episode-groups/{group_id}/apply
# ---------------------------------------------------------------------------


def test_list_episode_groups_returns_summaries_with_active_flag() -> None:
    """GET .../episode-groups flags the show's active_episode_group_id."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    show = _make_show(id=1, tmdb_id=100)
    show.active_episode_group_id = "group-b"

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_episode_groups = AsyncMock(
        return_value={
            "results": [
                {
                    "id": "group-a",
                    "name": "Native",
                    "type": 1,
                    "episode_count": 24,
                    "group_count": 1,
                },
                {
                    "id": "group-b",
                    "name": "US Broadcast",
                    "type": 6,
                    "episode_count": 12,
                    "group_count": 1,
                },
            ]
        }
    )

    app.dependency_overrides[get_session] = _session_override(single=show)
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        response = TestClient(app).get("/api/shows/1/episode-groups")
        assert response.status_code == 200
        body = response.json()
        by_id = {g["id"]: g for g in body}
        assert by_id["group-a"]["is_active"] is False
        assert by_id["group-b"]["is_active"] is True
        assert by_id["group-b"]["episode_count"] == 12
    finally:
        app.dependency_overrides.clear()


def test_list_episode_groups_returns_404_when_show_not_found() -> None:
    """GET .../episode-groups returns 404 when show doesn't exist."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).get("/api/shows/9999/episode-groups")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_list_episode_groups_returns_422_for_movie() -> None:
    """GET .../episode-groups rejects movies -- they have no TMDB episode_groups."""
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie")
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        response = TestClient(app).get("/api/shows/1/episode-groups")
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_apply_episode_group_returns_updated_episodes_and_counts() -> None:
    """POST .../episode-groups/{id}/apply returns the new episode list plus diff counts."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.orchestrators.tmdb_orchestrator import EpisodeGroupApplyResult

    show = _make_show(id=1)
    episode = _make_episode(id=10, show_id=1)

    async def _apply_session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalars.return_value.all.return_value = [episode]
        session.execute = AsyncMock(side_effect=[show_result, ep_result])
        yield session

    tmdb_mock = _make_tmdb_mock()
    app.dependency_overrides[get_session] = _apply_session
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with patch("jidou.orchestrators.tmdb_orchestrator.TMDBOrchestrator") as mock_orch:
            mock_orch.return_value.apply_episode_group = AsyncMock(
                return_value=EpisodeGroupApplyResult(
                    episodes_added=12,
                    episodes_removed=24,
                    orphaned_file_count=3,
                    orphaned_watched_count=1,
                )
            )
            response = TestClient(app).post("/api/shows/1/episode-groups/us-broadcast-id/apply")
        assert response.status_code == 200
        body = response.json()
        assert body["episodes_added"] == 12
        assert body["episodes_removed"] == 24
        assert body["orphaned_file_count"] == 3
        assert body["orphaned_watched_count"] == 1
        assert len(body["episodes"]) == 1
    finally:
        app.dependency_overrides.clear()


def test_apply_episode_group_returns_404_when_show_not_found() -> None:
    """POST .../episode-groups/{id}/apply returns 404 when show doesn't exist."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).post("/api/shows/9999/episode-groups/some-id/apply")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_apply_episode_group_returns_422_for_movie() -> None:
    """POST .../episode-groups/{id}/apply rejects movies."""
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie")
    app.dependency_overrides[get_session] = _session_override(single=show)
    try:
        response = TestClient(app).post("/api/shows/1/episode-groups/some-id/apply")
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# _infer_content_type helper
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "media_type,genres,genre_ids,original_language,origin_country,expected",
    [
        # Movies are always "movie" regardless of other fields.
        ("movie", None, None, None, None, "movie"),
        ("movie", [{"id": 16, "name": "Animation"}], None, "ja", ["JP"], "movie"),
        # Anime via genres objects: Animation genre + Japanese language.
        ("tv", [{"id": 16, "name": "Animation"}], None, "ja", None, "anime"),
        # Anime via genre_ids (search/trending card shape).
        ("tv", None, [16], "ja", None, "anime"),
        # Anime: Animation genre + JP origin country (even without ja language).
        ("tv", [{"id": 16, "name": "Animation"}], None, "en", ["JP"], "anime"),
        # Anime via genre_ids + JP origin.
        ("tv", None, [16, 18], "en", ["JP"], "anime"),
        # Not anime: Animation genre but not Japanese (e.g. Avatar).
        ("tv", [{"id": 16, "name": "Animation"}], None, "en", ["US"], "tv"),
        # Not anime: Japanese language but not animated (live action).
        ("tv", [{"id": 18, "name": "Drama"}], None, "ja", ["JP"], "tv"),
        # Default fallback.
        ("tv", None, None, "en", ["US"], "tv"),
        ("tv", [], [], None, None, "tv"),
    ],
)
def test_infer_content_type(
    media_type: str,
    genres: list[dict] | None,
    genre_ids: list[int] | None,
    original_language: str | None,
    origin_country: list[str] | None,
    expected: str,
) -> None:
    """_infer_content_type returns the correct routing category for each TMDB profile."""
    from jidou.schemas.show_schema import ShowCreate
    from jidou.services.show_creation import infer_content_type as _infer_content_type

    payload = ShowCreate(
        tmdb_id=1,
        title="Test",
        media_type=media_type,
        genres=genres,
        genre_ids=genre_ids,
        original_language=original_language,
        origin_country=origin_country,
    )
    assert _infer_content_type(payload) == expected


def test_create_show_infers_anime_content_type() -> None:
    """POST /api/shows without content_type infers 'anime' for Japanese animation."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    async def _new_session() -> AsyncMock:
        session = AsyncMock()
        result_no_hit = MagicMock()
        result_no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=result_no_hit)

        async def _flush() -> None:
            obj = session.add.call_args[0][0]
            obj.id = 42
            from datetime import UTC, datetime

            obj.created_at = datetime.now(UTC)
            obj.updated_at = datetime.now(UTC)

        session.flush = AsyncMock(side_effect=_flush)
        session.add = MagicMock()
        yield session

    app.dependency_overrides[get_session] = _new_session
    app.dependency_overrides[get_tmdb] = _make_tmdb_mock
    try:
        response = TestClient(app).post(
            "/api/shows",
            json={
                "tmdb_id": 1001,
                "title": "Demon Slayer",
                "media_type": "tv",
                "genres": [{"id": 16, "name": "Animation"}],
                "original_language": "ja",
                "origin_country": ["JP"],
            },
        )
        assert response.status_code == 201
        assert response.json()["content_type"] == "anime"
    finally:
        app.dependency_overrides.clear()


def test_create_show_syncs_episodes_for_new_show() -> None:
    """POST /api/shows calls TMDBOrchestrator.sync_show_episodes for a newly created show."""
    from datetime import UTC, datetime

    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    async def _new_session() -> AsyncMock:
        session = AsyncMock()
        result_no_hit = MagicMock()
        result_no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=result_no_hit)

        async def _flush() -> None:
            obj = session.add.call_args[0][0]
            obj.id = 77
            obj.created_at = datetime.now(UTC)
            obj.updated_at = datetime.now(UTC)

        session.flush = AsyncMock(side_effect=_flush)
        session.add = MagicMock()
        yield session

    async def _fake_tmdb() -> AsyncMock:
        return _make_tmdb_mock()

    app.dependency_overrides[get_session] = _new_session
    app.dependency_overrides[get_tmdb] = _fake_tmdb
    try:
        with patch("jidou.orchestrators._show_provisioning.TMDBOrchestrator") as mock_orch_cls:
            mock_orch = MagicMock()
            mock_orch.sync_show_episodes = AsyncMock()
            mock_orch_cls.return_value = mock_orch

            response = TestClient(app).post(
                "/api/shows",
                json={"tmdb_id": 2001, "title": "New Show", "media_type": "tv"},
            )
        assert response.status_code == 201
        mock_orch.sync_show_episodes.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


def test_create_show_episode_sync_failure_does_not_abort_creation() -> None:
    """POST /api/shows returns 201 even when episode sync raises an exception."""
    from datetime import UTC, datetime

    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    async def _new_session() -> AsyncMock:
        session = AsyncMock()
        result_no_hit = MagicMock()
        result_no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=result_no_hit)

        async def _flush() -> None:
            obj = session.add.call_args[0][0]
            obj.id = 78
            obj.created_at = datetime.now(UTC)
            obj.updated_at = datetime.now(UTC)

        session.flush = AsyncMock(side_effect=_flush)
        session.add = MagicMock()
        yield session

    async def _fake_tmdb() -> AsyncMock:
        return _make_tmdb_mock()

    app.dependency_overrides[get_session] = _new_session
    app.dependency_overrides[get_tmdb] = _fake_tmdb
    try:
        with patch("jidou.orchestrators._show_provisioning.TMDBOrchestrator") as mock_orch_cls:
            mock_orch = MagicMock()
            mock_orch.sync_show_episodes = AsyncMock(side_effect=RuntimeError("TMDB down"))
            mock_orch_cls.return_value = mock_orch

            response = TestClient(app).post(
                "/api/shows",
                json={"tmdb_id": 2002, "title": "Another Show", "media_type": "tv"},
            )
        assert response.status_code == 201
    finally:
        app.dependency_overrides.clear()


def test_create_show_commits_after_sync_before_alias_generation() -> None:
    """The show and any synced episodes commit before alias generation runs.

    Regression test for a Cursor Bugbot finding on PR-04: sync_show_episodes
    now only flushes (the caller owns the commit boundary). Without an
    explicit commit right after a successful sync, a subsequent DB-level
    failure during alias generation would roll back the sync's flushed
    episodes too, even though sync itself succeeded -- both steps are meant
    to be independently best-effort. Asserts the actual call order rather
    than just the response, since a mocked session can't demonstrate data
    loss directly.
    """
    from datetime import UTC, datetime

    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    call_order: list[str] = []

    async def _new_session() -> AsyncMock:
        session = AsyncMock()
        result_no_hit = MagicMock()
        result_no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=result_no_hit)

        async def _flush() -> None:
            obj = session.add.call_args[0][0]
            obj.id = 80
            obj.created_at = datetime.now(UTC)
            obj.updated_at = datetime.now(UTC)

        async def _commit() -> None:
            call_order.append("commit")

        session.flush = AsyncMock(side_effect=_flush)
        session.commit = AsyncMock(side_effect=_commit)
        session.add = MagicMock()
        yield session

    async def _fake_tmdb() -> AsyncMock:
        return _make_tmdb_mock()

    async def _sync_show_episodes(*_args: object, **_kwargs: object) -> None:
        call_order.append("sync")

    async def _generate_aliases(*_args: object, **_kwargs: object) -> None:
        call_order.append("alias")

    app.dependency_overrides[get_session] = _new_session
    app.dependency_overrides[get_tmdb] = _fake_tmdb
    try:
        with (
            patch("jidou.orchestrators._show_provisioning.TMDBOrchestrator") as mock_orch_cls,
            patch(
                "jidou.orchestrators._show_provisioning.generate_aliases",
                new_callable=AsyncMock,
                side_effect=_generate_aliases,
            ),
        ):
            mock_orch = MagicMock()
            mock_orch.sync_show_episodes = AsyncMock(side_effect=_sync_show_episodes)
            mock_orch_cls.return_value = mock_orch

            response = TestClient(app).post(
                "/api/shows",
                json={"tmdb_id": 2005, "title": "Commit Order Show", "media_type": "tv"},
            )

        assert response.status_code == 201
        # commit must land between sync and alias generation, not after both.
        assert call_order == ["sync", "commit", "alias"]
    finally:
        app.dependency_overrides.clear()


def test_create_show_skips_episode_sync_for_movies() -> None:
    """POST /api/shows with media_type=movie must not call sync_show_episodes."""
    from datetime import UTC, datetime

    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    async def _new_session() -> AsyncMock:
        session = AsyncMock()
        result_no_hit = MagicMock()
        result_no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=result_no_hit)

        async def _flush() -> None:
            obj = session.add.call_args[0][0]
            obj.id = 79
            obj.created_at = datetime.now(UTC)
            obj.updated_at = datetime.now(UTC)

        session.flush = AsyncMock(side_effect=_flush)
        session.add = MagicMock()
        yield session

    async def _fake_tmdb() -> AsyncMock:
        return _make_tmdb_mock()

    app.dependency_overrides[get_session] = _new_session
    app.dependency_overrides[get_tmdb] = _fake_tmdb
    try:
        with patch(
            "jidou.orchestrators.show_creation_orchestrator.TMDBOrchestrator"
        ) as mock_orch_cls:
            mock_orch = MagicMock()
            mock_orch.sync_show_episodes = AsyncMock()
            mock_orch_cls.return_value = mock_orch

            response = TestClient(app).post(
                "/api/shows",
                json={"tmdb_id": 2003, "title": "Some Movie", "media_type": "movie"},
            )
        assert response.status_code == 201
        mock_orch.sync_show_episodes.assert_not_awaited()
    finally:
        app.dependency_overrides.clear()


def test_create_show_db_error_during_sync_propagates() -> None:
    """POST /api/shows propagates SQLAlchemyError from sync so the show is not silently lost."""
    from datetime import UTC, datetime

    from sqlalchemy.exc import OperationalError

    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    async def _new_session() -> AsyncMock:
        session = AsyncMock()
        result_no_hit = MagicMock()
        result_no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=result_no_hit)

        async def _flush() -> None:
            obj = session.add.call_args[0][0]
            obj.id = 80
            obj.created_at = datetime.now(UTC)
            obj.updated_at = datetime.now(UTC)

        session.flush = AsyncMock(side_effect=_flush)
        session.add = MagicMock()
        yield session

    async def _fake_tmdb() -> AsyncMock:
        return _make_tmdb_mock()

    app.dependency_overrides[get_session] = _new_session
    app.dependency_overrides[get_tmdb] = _fake_tmdb
    try:
        with patch("jidou.orchestrators._show_provisioning.TMDBOrchestrator") as mock_orch_cls:
            mock_orch = MagicMock()
            mock_orch.sync_show_episodes = AsyncMock(
                side_effect=OperationalError("conn lost", None, None)
            )
            mock_orch_cls.return_value = mock_orch

            response = TestClient(app, raise_server_exceptions=False).post(
                "/api/shows",
                json={"tmdb_id": 2004, "title": "DB Fail Show", "media_type": "tv"},
            )
        assert response.status_code == 500
    finally:
        app.dependency_overrides.clear()


def test_create_show_respects_explicit_content_type() -> None:
    """POST /api/shows with an explicit content_type does not overwrite it."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    async def _new_session() -> AsyncMock:
        session = AsyncMock()
        result_no_hit = MagicMock()
        result_no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=result_no_hit)

        async def _flush() -> None:
            obj = session.add.call_args[0][0]
            obj.id = 43
            from datetime import UTC, datetime

            obj.created_at = datetime.now(UTC)
            obj.updated_at = datetime.now(UTC)

        session.flush = AsyncMock(side_effect=_flush)
        session.add = MagicMock()
        yield session

    app.dependency_overrides[get_session] = _new_session
    app.dependency_overrides[get_tmdb] = _make_tmdb_mock
    try:
        response = TestClient(app).post(
            "/api/shows",
            json={
                "tmdb_id": 1002,
                "title": "Avatar",
                "media_type": "tv",
                "genres": [{"id": 16, "name": "Animation"}],
                "original_language": "en",
                "origin_country": ["US"],
                "content_type": "tv",  # user explicitly set this; must not be overwritten
            },
        )
        assert response.status_code == 201
        assert response.json()["content_type"] == "tv"
    finally:
        app.dependency_overrides.clear()


def test_create_show_backfills_full_tmdb_metadata_from_search_card() -> None:
    """POST /api/shows fetches full TMDB details, not just the search-card payload.

    Regression test: the search/trending card shape only carries genre_ids
    (a flat int list), never the full genres objects, and creating a show
    directly from that payload used to leave genres/external_ids/etc.
    permanently null. The route must now fetch full details and use them.
    """
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    async def _new_session() -> AsyncMock:
        session = AsyncMock()
        result_no_hit = MagicMock()
        result_no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=result_no_hit)

        async def _flush() -> None:
            obj = session.add.call_args[0][0]
            obj.id = 3001
            from datetime import UTC, datetime

            obj.created_at = datetime.now(UTC)
            obj.updated_at = datetime.now(UTC)

        session.flush = AsyncMock(side_effect=_flush)
        session.add = MagicMock()
        yield session

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(
        return_value={
            **_TMDB_DETAIL,
            "genres": [{"id": 16, "name": "Animation"}, {"id": 35, "name": "Comedy"}],
        }
    )
    tmdb_mock.get_external_ids = AsyncMock(return_value={"imdb_id": "tt1234567"})

    app.dependency_overrides[get_session] = _new_session
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        # A real search card: genre_ids only, no genres objects.
        response = TestClient(app).post(
            "/api/shows",
            json={
                "tmdb_id": 3001,
                "title": "Search Card Show",
                "media_type": "tv",
                "genre_ids": [16, 35],
            },
        )
        assert response.status_code == 201
        body = response.json()
        assert body["genres"] == [
            {"id": 16, "name": "Animation"},
            {"id": 35, "name": "Comedy"},
        ]
        assert body["external_ids"] == {"imdb_id": "tt1234567"}
        tmdb_mock.get_details.assert_awaited_once_with(3001, media_type="tv")
    finally:
        app.dependency_overrides.clear()


def test_create_show_falls_back_to_search_card_on_tmdb_fetch_failure() -> None:
    """POST /api/shows still creates the show if the details fetch fails.

    The full-details fetch is best-effort -- a transient TMDB failure must
    not block show creation, falling back to the sparse search-card payload
    (title, media_type, etc.) instead of aborting with an error.
    """
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    async def _new_session() -> AsyncMock:
        session = AsyncMock()
        result_no_hit = MagicMock()
        result_no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=result_no_hit)

        async def _flush() -> None:
            obj = session.add.call_args[0][0]
            obj.id = 3002
            from datetime import UTC, datetime

            obj.created_at = datetime.now(UTC)
            obj.updated_at = datetime.now(UTC)

        session.flush = AsyncMock(side_effect=_flush)
        session.add = MagicMock()
        yield session

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_details = AsyncMock(side_effect=Exception("TMDB unavailable"))

    app.dependency_overrides[get_session] = _new_session
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        response = TestClient(app).post(
            "/api/shows",
            json={"tmdb_id": 3002, "title": "Fallback Show", "media_type": "tv"},
        )
        assert response.status_code == 201
        assert response.json()["title"] == "Fallback Show"
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# POST /api/shows/{show_id}/episodes/{episode_id}/begin-rematch
# ---------------------------------------------------------------------------


def _make_tracked_episode(*, id: int = 10, show_id: int = 1) -> MagicMock:
    ep = _make_episode(id=id, show_id=show_id)
    ep.file_tracked = True
    ep.tracked_filename = "/media/shows/show/Season 01/show.s01e01.mkv"
    ep.tracked_source = "match"
    ep.file_tracked_at = None
    return ep


def test_begin_episode_rematch_returns_404_when_show_missing() -> None:
    """Returns 404 when the show does not exist."""
    from jidou.database import get_session

    async def _session() -> AsyncMock:
        session = AsyncMock()
        no_hit = MagicMock()
        no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=no_hit)
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/9999/episodes/1/begin-rematch")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_begin_episode_rematch_returns_404_when_episode_missing() -> None:
    """Returns 404 when the episode does not exist."""
    from jidou.database import get_session

    show = _make_show(id=1)

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(side_effect=[show_result, ep_result])
        session.flush = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/1/episodes/9999/begin-rematch")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_begin_episode_rematch_returns_422_when_not_tracked() -> None:
    """Returns 422 when the episode is not tracked."""
    from jidou.database import get_session

    show = _make_show(id=1)
    ep = _make_episode(id=10, show_id=1)
    ep.file_tracked = False

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        session.execute = AsyncMock(side_effect=[show_result, ep_result])
        session.flush = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/1/episodes/10/begin-rematch")
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_begin_episode_rematch_resets_backing_file() -> None:
    """With a backing DownloadedFile, returns it without changing its status.

    Status is intentionally NOT reset to DOWNLOADED — doing so would enrol the
    file in the match-orchestrator before the user confirms, creating a race.
    """
    from jidou.database import get_session
    from jidou.models.downloaded_file import DownloadedFile, FileStatus

    show = _make_show(id=1)
    ep = _make_tracked_episode(id=10, show_id=1)
    backing = MagicMock(spec=DownloadedFile)
    backing.id = 99
    backing.show_id = 1
    backing.episode_id = 10
    backing.original_filename = "show.s01e01.mkv"
    backing.remote_path = "/path/show.s01e01.mkv"
    backing.local_path = "/staging/show.s01e01.mkv"
    backing.file_size = 1_000_000
    backing.hash_sha256 = None
    backing.status = FileStatus.ROUTED
    backing.matched_by = None
    backing.ignored_reason = None
    backing.error_message = None
    backing.parsed_show_name = None
    backing.parsed_season = 1
    backing.parsed_episode = 1
    backing.parsed_confidence = None
    backing.parsed_content_type = None
    from datetime import UTC, datetime

    backing.created_at = datetime.now(UTC)
    backing.updated_at = datetime.now(UTC)
    backing.show = None
    backing.episode = None

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        file_result = MagicMock()
        file_result.scalar_one_or_none.return_value = backing
        session.execute = AsyncMock(side_effect=[show_result, ep_result, file_result])
        session.flush = AsyncMock()
        session.refresh = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/1/episodes/10/begin-rematch")
        assert response.status_code == 200
        # Episode tracking must NOT be cleared by begin-rematch
        assert ep.file_tracked is True
        # Status must NOT be changed — keep ROUTED to avoid auto-match race
        assert backing.status == FileStatus.ROUTED
    finally:
        app.dependency_overrides.clear()


def test_begin_episode_rematch_returns_422_for_import_episode() -> None:
    """With no backing DownloadedFile, returns 422 directing caller to assign-import."""
    from jidou.database import get_session

    show = _make_show(id=1)
    ep = _make_tracked_episode(id=10, show_id=1)
    ep.tracked_source = "import"

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        no_backing = MagicMock()
        no_backing.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(side_effect=[show_result, ep_result, no_backing])
        session.flush = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/1/episodes/10/begin-rematch")
        assert response.status_code == 422
        assert "assign-import" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# POST /api/shows/{show_id}/episodes/{episode_id}/assign-import
# ---------------------------------------------------------------------------


def test_assign_import_returns_404_when_show_missing() -> None:
    """Returns 404 when the show does not exist."""
    from jidou.database import get_session

    async def _session() -> AsyncMock:
        session = AsyncMock()
        result = MagicMock()
        result.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=result)
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/9999/episodes/1/assign-import",
            json={"filename": "/media/show/ep.mkv"},
        )
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_assign_import_returns_404_when_episode_missing() -> None:
    """Returns 404 when the target episode does not exist."""
    from jidou.database import get_session

    show = _make_show(id=1)

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(side_effect=[show_result, ep_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/episodes/9999/assign-import",
            json={"filename": "/media/show/ep.mkv"},
        )
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_assign_import_returns_422_when_filename_not_in_import_pool() -> None:
    """Returns 422 when the filename is not import-tracked by any episode in the show."""
    from jidou.database import get_session

    show = _make_show(id=1)
    ep = _make_tracked_episode(id=10, show_id=1)

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        source_result = MagicMock()
        source_result.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(side_effect=[show_result, ep_result, source_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/episodes/10/assign-import",
            json={"filename": "/media/show/nonexistent.mkv"},
        )
        assert response.status_code == 422
        assert "import pool" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_assign_import_returns_422_when_target_is_download_backed() -> None:
    """Returns 422 when the target episode is tracked via a downloaded file."""
    from jidou.database import get_session

    show = _make_show(id=1)
    source_ep = _make_tracked_episode(id=5, show_id=1)
    source_ep.tracked_filename = "/media/show/ep05.mkv"
    source_ep.tracked_source = "import"
    # Target is match-backed — must not be overwritten by assign-import.
    target_ep = _make_tracked_episode(id=10, show_id=1)
    target_ep.tracked_source = "match"
    target_ep.tracked_filename = "/media/show/ep10.mkv"

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        target_result = MagicMock()
        target_result.scalar_one_or_none.return_value = target_ep
        source_result = MagicMock()
        source_result.scalar_one_or_none.return_value = source_ep
        session.execute = AsyncMock(side_effect=[show_result, target_result, source_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/episodes/10/assign-import",
            json={"filename": "/media/show/ep05.mkv"},
        )
        assert response.status_code == 422
        assert "downloaded file" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_assign_import_swaps_when_target_already_tracked() -> None:
    """When both source and target hold import filenames, the two are swapped.

    This keeps the displaced filename in the pool so it can be reassigned
    in a subsequent operation — the pool never shrinks mid-session.
    """
    from jidou.database import get_session

    show = _make_show(id=1)
    source_ep = _make_tracked_episode(id=5, show_id=1)
    source_ep.tracked_filename = "/media/show/ep05.mkv"
    source_ep.tracked_source = "import"
    target_ep = _make_tracked_episode(id=10, show_id=1)
    target_ep.tracked_filename = "/media/show/ep10.mkv"
    target_ep.tracked_source = "import"

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        target_result = MagicMock()
        target_result.scalar_one_or_none.return_value = target_ep
        source_result = MagicMock()
        source_result.scalar_one_or_none.return_value = source_ep
        no_synthetic_file = MagicMock()
        no_synthetic_file.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(
            side_effect=[
                show_result,
                target_result,
                source_result,
                no_synthetic_file,  # resync for displaced filename -> source_ep
                no_synthetic_file,  # resync for payload.filename -> target_ep
            ]
        )
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/episodes/10/assign-import",
            json={"filename": "/media/show/ep05.mkv"},
        )
        assert response.status_code == 200
        assert response.json() == {"ok": True}
        # Target gets the requested filename
        assert target_ep.tracked_filename == "/media/show/ep05.mkv"
        assert target_ep.tracked_source == "import"
        assert target_ep.file_tracked is True
        # Source receives target's displaced filename (swap — keeps it in the pool)
        assert source_ep.tracked_filename == "/media/show/ep10.mkv"
        assert source_ep.tracked_source == "import"
        assert source_ep.file_tracked is True
    finally:
        app.dependency_overrides.clear()


def test_assign_import_repoints_synthetic_files_to_new_episodes() -> None:
    """Swapping filenames also repoints each synthetic DownloadedFile's episode_id.

    Without this, the display-only file created by path-import (see
    PathImportOrchestrator._create_synthetic_import_file) would keep pointing
    at whichever episode held the filename before reassignment, so the Files
    page would list it under the wrong episode.
    """
    from jidou.database import get_session

    show = _make_show(id=1)
    source_ep = _make_tracked_episode(id=5, show_id=1)
    source_ep.tracked_filename = "/media/show/ep05.mkv"
    source_ep.tracked_source = "import"
    source_ep.season_number = 1
    source_ep.episode_number = 5
    target_ep = _make_tracked_episode(id=10, show_id=1)
    target_ep.tracked_filename = "/media/show/ep10.mkv"
    target_ep.tracked_source = "import"
    target_ep.season_number = 1
    target_ep.episode_number = 10

    displaced_file = MagicMock(episode_id=10)  # currently on target_ep
    reassigned_file = MagicMock(episode_id=5)  # currently on source_ep

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        target_result = MagicMock()
        target_result.scalar_one_or_none.return_value = target_ep
        source_result = MagicMock()
        source_result.scalar_one_or_none.return_value = source_ep
        displaced_file_result = MagicMock()
        displaced_file_result.scalar_one_or_none.return_value = displaced_file
        reassigned_file_result = MagicMock()
        reassigned_file_result.scalar_one_or_none.return_value = reassigned_file
        session.execute = AsyncMock(
            side_effect=[
                show_result,
                target_result,
                source_result,
                displaced_file_result,  # resync for displaced ("ep10.mkv") -> source_ep
                reassigned_file_result,  # resync for payload ("ep05.mkv") -> target_ep
            ]
        )
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/episodes/10/assign-import",
            json={"filename": "/media/show/ep05.mkv"},
        )
        assert response.status_code == 200
        # The file for "ep10.mkv" (displaced back to source) now points at source_ep.
        assert displaced_file.episode_id == source_ep.id
        # The file for "ep05.mkv" (assigned to target) now points at target_ep.
        assert reassigned_file.episode_id == target_ep.id
        # Regression test (issue #424): parsed_season/parsed_episode must move
        # with episode_id, or a later rematch would use a stale key and
        # silently relink to the wrong episode instead of correctly orphaning.
        assert displaced_file.parsed_season == source_ep.season_number
        assert displaced_file.parsed_episode == source_ep.episode_number
        assert reassigned_file.parsed_season == target_ep.season_number
        assert reassigned_file.parsed_episode == target_ep.episode_number
    finally:
        app.dependency_overrides.clear()


def test_assign_import_clears_source_when_target_untracked() -> None:
    """When target is untracked, source is cleared (no filename to displace)."""
    from jidou.database import get_session

    show = _make_show(id=1)
    source_ep = _make_tracked_episode(id=5, show_id=1)
    source_ep.tracked_filename = "/media/show/ep05.mkv"
    source_ep.tracked_source = "import"
    target_ep = _make_tracked_episode(id=10, show_id=1)
    target_ep.file_tracked = False
    target_ep.tracked_filename = None
    target_ep.tracked_source = None

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        target_result = MagicMock()
        target_result.scalar_one_or_none.return_value = target_ep
        source_result = MagicMock()
        source_result.scalar_one_or_none.return_value = source_ep
        no_synthetic_file = MagicMock()
        no_synthetic_file.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(
            side_effect=[
                show_result,
                target_result,
                source_result,
                no_synthetic_file,  # resync for payload.filename -> target_ep
            ]
        )
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/episodes/10/assign-import",
            json={"filename": "/media/show/ep05.mkv"},
        )
        assert response.status_code == 200
        # Target receives the filename
        assert target_ep.tracked_filename == "/media/show/ep05.mkv"
        assert target_ep.file_tracked is True
        # Source is cleared (no displaced filename to give back)
        assert source_ep.file_tracked is False
        assert source_ep.tracked_filename is None
    finally:
        app.dependency_overrides.clear()


def test_assign_import_no_op_when_source_equals_target() -> None:
    """When the filename is already on the target episode, nothing changes."""
    from jidou.database import get_session

    show = _make_show(id=1)
    ep = _make_tracked_episode(id=10, show_id=1)
    ep.tracked_filename = "/media/show/ep10.mkv"
    ep.tracked_source = "import"

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        target_result = MagicMock()
        target_result.scalar_one_or_none.return_value = ep
        source_result = MagicMock()
        source_result.scalar_one_or_none.return_value = ep  # same episode
        no_synthetic_file = MagicMock()
        no_synthetic_file.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(
            side_effect=[
                show_result,
                target_result,
                source_result,
                no_synthetic_file,  # resync for payload.filename -> target_ep
            ]
        )
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/episodes/10/assign-import",
            json={"filename": "/media/show/ep10.mkv"},
        )
        assert response.status_code == 200
        # Episode tracking unchanged
        assert ep.file_tracked is True
        assert ep.tracked_filename == "/media/show/ep10.mkv"
    finally:
        app.dependency_overrides.clear()


def test_begin_episode_rematch_with_file_id_returns_404_when_not_found() -> None:
    """Returns 404 when the specified file_id is not linked to the episode."""
    from jidou.database import get_session

    show = _make_show(id=1)
    ep = _make_tracked_episode(id=10, show_id=1)

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        file_result = MagicMock()
        file_result.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(side_effect=[show_result, ep_result, file_result])
        session.flush = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/1/episodes/10/begin-rematch?file_id=999")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# POST /api/shows/{show_id}/episodes/{episode_id}/link-file
# ---------------------------------------------------------------------------


def _make_linked_file(
    *, show_id: int = 1, episode_id: int | None = 10, raw_path: str = "/media/show/ep01.mkv"
) -> MagicMock:
    """Build a minimal synthetic DownloadedFile mock suitable for FileRead responses."""
    from datetime import UTC, datetime

    from jidou.models.downloaded_file import DownloadedFile, FileStatus

    f = MagicMock(spec=DownloadedFile)
    f.id = 55
    f.show_id = show_id
    f.episode_id = episode_id
    f.original_filename = "ep01.mkv"
    f.remote_path = f"synthetic-import://{raw_path}"
    f.local_path = raw_path
    f.file_size = 0
    f.hash_sha256 = None
    f.status = FileStatus.ROUTED
    f.matched_by = None
    f.ignored_reason = None
    f.error_message = None
    f.parsed_show_name = None
    f.parsed_season = None
    f.parsed_episode = None
    f.parsed_confidence = None
    f.parsed_content_type = None
    f.created_at = datetime.now(UTC)
    f.updated_at = datetime.now(UTC)
    f.show = None
    f.episode = None
    return f


def test_link_file_returns_404_when_show_missing() -> None:
    """Returns 404 when the show does not exist."""
    from jidou.database import get_session

    async def _session() -> AsyncMock:
        session = AsyncMock()
        no_hit = MagicMock()
        no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=no_hit)
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/9999/episodes/1/link-file",
            json={"path": "/media/show/ep01.mkv"},
        )
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_link_file_returns_404_when_episode_missing() -> None:
    """Returns 404 when the episode does not exist."""
    from jidou.database import get_session

    show = _make_show(id=1)

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(side_effect=[show_result, ep_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/episodes/9999/link-file",
            json={"path": "/media/show/ep01.mkv"},
        )
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_link_file_returns_422_when_episode_already_tracked() -> None:
    """Returns 422 when the episode is already tracked by a file or import."""
    from jidou.database import get_session

    show = _make_show(id=1, local_path="/media/show")
    ep = _make_tracked_episode(id=10, show_id=1)

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        holders = MagicMock()  # nothing is known to be missing
        holders.scalars.return_value.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, ep_result, holders])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/episodes/10/link-file",
            json={"path": "/media/show/ep01.mkv"},
        )
        assert response.status_code == 422
        assert "already tracked" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_link_file_returns_422_when_path_does_not_exist(tmp_path: Path) -> None:
    """Returns 422 when the given path does not point to an existing file."""
    from jidou.database import get_session

    show = _make_show(id=1, local_path=str(tmp_path))
    ep = _make_episode(id=10, show_id=1)
    missing_path = str(tmp_path / "does-not-exist.mkv")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        holders = MagicMock()  # nothing is known to be missing
        holders.scalars.return_value.all.return_value = []
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        session.execute = AsyncMock(side_effect=[show_result, ep_result, holders])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/episodes/10/link-file",
            json={"path": missing_path},
        )
        assert response.status_code == 422
        assert "No file exists" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("escape", ["outside_dir", "parent_traversal"])
def test_link_file_returns_422_when_path_is_outside_show_local_path(
    tmp_path: Path, escape: str
) -> None:
    """Regression (code-scanning py/path-injection): the path must stay under show.local_path.

    The real file exists and the episode is tracked with replace=true, so only
    the containment check can reject it. The old tracking must be left
    untouched, and the response must not echo the offending path.
    """
    from jidou.database import get_session

    library = tmp_path / "show"
    library.mkdir()
    outside_file = tmp_path / "secret.mkv"
    outside_file.write_text("data")
    raw_path = str(outside_file) if escape == "outside_dir" else str(library / ".." / "secret.mkv")

    show = _make_show(id=1, local_path=str(library))
    ep = _make_tracked_episode(id=10, show_id=1)
    tracked_before = ep.file_tracked

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        session.execute = AsyncMock(side_effect=[show_result, ep_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/episodes/10/link-file",
            json={"path": raw_path, "replace": True},
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert "inside the show's local path" in detail
        assert "secret.mkv" not in detail
        assert ep.file_tracked == tracked_before  # replace did not detach anything
    finally:
        app.dependency_overrides.clear()


def test_link_file_returns_422_when_show_has_no_local_path(tmp_path: Path) -> None:
    """Without a configured local path there is nothing to confine the file to."""
    from jidou.database import get_session

    show = _make_show(id=1)  # local_path=None
    ep = _make_episode(id=10, show_id=1)
    real_file = tmp_path / "ep01.mkv"
    real_file.write_text("data")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        session.execute = AsyncMock(side_effect=[show_result, ep_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/episodes/10/link-file",
            json={"path": str(real_file)},
        )
        assert response.status_code == 422
        assert "no local path" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_link_file_creates_synthetic_file_and_tracks_episode(tmp_path: Path) -> None:
    """On success, marks the episode tracked (source=import) and returns the file."""
    from jidou.database import get_session

    show = _make_show(id=1, local_path=str(tmp_path))
    ep = _make_episode(id=10, show_id=1)
    real_file = tmp_path / "ep01.mkv"
    real_file.write_text("data")
    raw_path = str(real_file)

    linked = _make_linked_file(show_id=1, episode_id=10, raw_path=raw_path)

    captured: list[AsyncMock] = []

    async def _session() -> AsyncMock:
        session = AsyncMock()
        holders = MagicMock()  # nothing is known to be missing
        holders.scalars.return_value.all.return_value = []
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        rows_result = MagicMock()
        rows_result.scalars.return_value.all.return_value = []
        dedup_result = MagicMock()
        dedup_result.scalar_one_or_none.return_value = None
        refetch_result = MagicMock()
        refetch_result.scalar_one.return_value = linked
        session.execute = AsyncMock(
            side_effect=[show_result, ep_result, holders, rows_result, dedup_result, refetch_result]
        )
        nested_ctx = AsyncMock()
        nested_ctx.__aenter__.return_value = None
        nested_ctx.__aexit__.return_value = False
        session.begin_nested = MagicMock(return_value=nested_ctx)
        session.add = MagicMock()
        session.commit = AsyncMock()
        captured.append(session)
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/episodes/10/link-file",
            json={"path": raw_path},
        )
        assert response.status_code == 200
        assert ep.file_tracked is True
        assert ep.tracked_source == "import"
        # The file was outside its season folder, so it is moved there first.
        assert ep.tracked_filename == str(tmp_path / "Season 01" / "ep01.mkv")
        assert Path(ep.tracked_filename).is_file()
        assert not real_file.exists()
        assert response.json()["id"] == linked.id
        # Regression test (issue #424): without these, a later rematch's
        # Phase 3 orphan-relink pass can never find this row.
        created_file = captured[0].add.call_args[0][0]
        assert created_file.parsed_season == ep.season_number
        assert created_file.parsed_episode == ep.episode_number
    finally:
        app.dependency_overrides.clear()


@pytest.mark.skipif(
    sys.platform != "linux",
    reason=(
        "Reproducing this requires creating a file with a raw non-UTF-8 byte in its name. "
        "NTFS (Windows) stores filenames as UTF-16; APFS (macOS) rejects the write outright "
        "(OSError: Illegal byte sequence). Linux — and the production Docker containers, "
        "which are always Linux — treats filenames as opaque bytes."
    ),
)
def test_link_file_with_percent_encoded_non_utf8_path(tmp_path: Path) -> None:
    """A path percent-encoded by path_transport (non-UTF-8 filename) still links correctly.

    Regression test: scan-local-files must encode raw_path so it survives JSON
    (see path_transport.encode_path_bytes); link-file must decode it back to
    the exact on-disk bytes before checking Path.is_file(), or every file
    whose name needed encoding would 422 as "not found" despite existing.
    """
    import os

    from jidou.database import get_session
    from jidou.services.path_transport import encode_path_bytes

    show = _make_show(id=1, local_path=str(tmp_path))
    ep = _make_episode(id=10, show_id=1)

    # Byte 0xE9 is 'é' in Latin-1/cp1252 but invalid standalone UTF-8.
    bad_name = b"Am\xe9lie.mkv"
    full_path_bytes = os.path.join(os.fsencode(str(tmp_path)), bad_name)
    with open(full_path_bytes, "wb") as f:
        f.write(b"x")
    raw_path = os.fsdecode(full_path_bytes)
    encoded_path = encode_path_bytes(raw_path)
    assert encoded_path != raw_path  # sanity: the bad byte really did get escaped

    linked = _make_linked_file(show_id=1, episode_id=10, raw_path=encoded_path)

    async def _session() -> AsyncMock:
        session = AsyncMock()
        holders = MagicMock()  # nothing is known to be missing
        holders.scalars.return_value.all.return_value = []
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        rows_result = MagicMock()
        rows_result.scalars.return_value.all.return_value = []
        dedup_result = MagicMock()
        dedup_result.scalar_one_or_none.return_value = None
        refetch_result = MagicMock()
        refetch_result.scalar_one.return_value = linked
        session.execute = AsyncMock(
            side_effect=[show_result, ep_result, holders, rows_result, dedup_result, refetch_result]
        )
        nested_ctx = AsyncMock()
        nested_ctx.__aenter__.return_value = None
        nested_ctx.__aexit__.return_value = False
        session.begin_nested = MagicMock(return_value=nested_ctx)
        session.add = MagicMock()
        session.commit = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/episodes/10/link-file",
            json={"path": encoded_path},
        )
        assert response.status_code == 200
        assert ep.file_tracked is True
        # Stored form stays encoded — always JSON/DB-safe, and deterministic
        # so a later scan's dedup check compares like-for-like. The file was
        # moved into its season folder, byte-for-byte name intact.
        moved = os.path.join(os.fsencode(str(tmp_path)), b"Season 01", bad_name)
        assert ep.tracked_filename == encode_path_bytes(os.fsdecode(moved))
        assert os.path.isfile(moved)
    finally:
        app.dependency_overrides.clear()


def test_link_file_replace_detaches_old_backing_file_and_links_new_path(tmp_path: Path) -> None:
    """replace=true unlinks the episode's old backing file, then links the new path.

    Covers the season-directory-consolidation case: a file already tracking an
    episode gets moved on disk, scan-local-files reports the new location as
    'conflict', and replace=true is how the user resolves it in one call
    instead of a Fix Eps + rescan round trip.
    """
    from jidou.database import get_session
    from jidou.models.downloaded_file import FileStatus

    show = _make_show(id=1, local_path=str(tmp_path))
    ep = _make_tracked_episode(id=10, show_id=1)

    old_file = MagicMock()
    old_file.episode_id = ep.id
    old_file.matched_by = "manual"
    old_file.remote_path = "sftp://remote/old/season-dir/ep01.mkv"
    old_file.status = FileStatus.ROUTED

    real_file = tmp_path / "ep01-correct-season.mkv"
    real_file.write_text("data")
    raw_path = str(real_file)
    linked = _make_linked_file(show_id=1, episode_id=10, raw_path=raw_path)

    async def _session() -> AsyncMock:
        session = AsyncMock()
        holders = MagicMock()  # nothing is known to be missing
        holders.scalars.return_value.all.return_value = []
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        backing_result = MagicMock()
        backing_result.scalars.return_value.all.return_value = [old_file]
        rows_result = MagicMock()
        rows_result.scalars.return_value.all.return_value = []
        dedup_result = MagicMock()
        dedup_result.scalar_one_or_none.return_value = None
        refetch_result = MagicMock()
        refetch_result.scalar_one.return_value = linked
        session.execute = AsyncMock(
            side_effect=[
                show_result,
                ep_result,
                holders,
                backing_result,
                rows_result,
                dedup_result,
                refetch_result,
            ]
        )
        nested_ctx = AsyncMock()
        nested_ctx.__aenter__.return_value = None
        nested_ctx.__aexit__.return_value = False
        session.begin_nested = MagicMock(return_value=nested_ctx)
        session.add = MagicMock()
        session.commit = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/episodes/10/link-file",
            json={"path": raw_path, "replace": True},
        )
        assert response.status_code == 200
        assert old_file.episode_id is None
        assert old_file.matched_by == MatchedBy.MANUAL
        assert old_file.status == FileStatus.UNMATCHED
        assert ep.file_tracked is True
        assert ep.tracked_source == "import"
        assert ep.tracked_filename == str(tmp_path / "Season 01" / real_file.name)
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# DELETE /api/shows/{show_id}/episodes/{episode_id}/tracking
# ---------------------------------------------------------------------------


def test_clear_episode_tracking_returns_404_when_show_missing() -> None:
    """Returns 404 when the show does not exist."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _two_query_session(None, None)
    try:
        response = TestClient(app).delete("/api/shows/9999/episodes/1/tracking")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_clear_episode_tracking_returns_404_when_episode_missing() -> None:
    """Returns 404 when the episode does not exist."""
    from jidou.database import get_session

    show = _make_show(id=1)
    app.dependency_overrides[get_session] = _two_query_session(show, None)
    try:
        response = TestClient(app).delete("/api/shows/1/episodes/9999/tracking")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_clear_episode_tracking_returns_422_when_not_tracked() -> None:
    """Returns 422 when the episode has no tracking to clear."""
    from jidou.database import get_session

    show = _make_show(id=1)
    ep = _make_episode(id=10, show_id=1)
    app.dependency_overrides[get_session] = _two_query_session(show, ep)
    try:
        response = TestClient(app).delete("/api/shows/1/episodes/10/tracking")
        assert response.status_code == 422
        assert "not tracked" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_clear_episode_tracking_detaches_download_backed_file() -> None:
    """Clears episode tracking and resets its real backing file to unmatched."""
    from jidou.database import get_session
    from jidou.models.downloaded_file import FileStatus

    show = _make_show(id=1)
    ep = _make_tracked_episode(id=10, show_id=1)

    backing_file = MagicMock()
    backing_file.episode_id = ep.id
    backing_file.matched_by = "heuristic"
    backing_file.remote_path = "sftp://remote/show/ep01.mkv"
    backing_file.status = FileStatus.ROUTED

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        backing_result = MagicMock()
        backing_result.scalars.return_value.all.return_value = [backing_file]
        session.execute = AsyncMock(side_effect=[show_result, ep_result, backing_result])
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        session.refresh = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).delete("/api/shows/1/episodes/10/tracking")
        assert response.status_code == 200
        assert ep.file_tracked is False
        assert ep.tracked_filename is None
        assert ep.tracked_source is None
        assert backing_file.episode_id is None
        assert backing_file.matched_by == MatchedBy.MANUAL
        assert backing_file.status == FileStatus.UNMATCHED
    finally:
        app.dependency_overrides.clear()


def test_clear_episode_tracking_deletes_synthetic_file_instead_of_orphaning_it() -> None:
    """Clearing an import-tracked episode deletes its synthetic file row outright.

    Regression test (Bugbot finding on PR #540): merely nulling episode_id
    left the synthetic row permanently stuck -- still keyed to the show, so
    scan-local-files' existing-path dedup check (by show_id, not episode_id)
    would hide the file from every future scan, and
    create_synthetic_import_file's remote_path-keyed idempotency would hand
    back the same stale, still-unlinked row on a later link-file call instead
    of creating a fresh one. Deleting it lets the file be rediscovered and
    re-linked normally.
    """
    from jidou.database import get_session

    show = _make_show(id=1)
    ep = _make_episode(id=10, show_id=1)
    ep.file_tracked = True
    ep.tracked_filename = "/media/show/ep01.mkv"
    ep.tracked_source = "import"

    synthetic_file = MagicMock()
    synthetic_file.episode_id = ep.id
    synthetic_file.remote_path = "synthetic-import:///media/show/ep01.mkv"

    captured: list[AsyncMock] = []

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        backing_result = MagicMock()
        backing_result.scalars.return_value.all.return_value = [synthetic_file]
        session.execute = AsyncMock(side_effect=[show_result, ep_result, backing_result])
        session.delete = AsyncMock()
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        session.refresh = AsyncMock()
        captured.append(session)
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).delete("/api/shows/1/episodes/10/tracking")
        assert response.status_code == 200
        assert ep.file_tracked is False
        captured[0].delete.assert_called_once_with(synthetic_file)
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# GET /api/shows/tmdb/discover
# ---------------------------------------------------------------------------


def _make_seed_entry(
    *, tmdb_id: int, media_type: str = "tv", title: str = "Seed Show"
) -> MagicMock:
    """Build a WatchlistEntry mock carrying a minimal Show for discover seeding."""
    show = MagicMock()
    show.id = tmdb_id
    show.tmdb_id = tmdb_id
    show.media_type = media_type
    show.title = title
    entry = MagicMock()
    entry.show = show
    return entry


def test_discover_cache_hit_skips_tmdb_calls() -> None:
    """A warm cache short-circuits before any recommendations/trending calls."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.services.cache import cache

    seed_entry = _make_seed_entry(tmdb_id=100, title="Attack on Titan")
    cached_payload = [
        {"id": 5, "media_type": "tv", "name": "Cached Show", "seeded_from": ["Attack on Titan"]}
    ]

    async def _session() -> AsyncMock:
        session = AsyncMock()
        seed_result = MagicMock()
        seed_result.scalars.return_value.all.return_value = [seed_entry]
        session.execute = AsyncMock(return_value=seed_result)
        yield session

    tmdb_mock = _make_tmdb_mock()
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with patch.object(cache, "get", AsyncMock(return_value=cached_payload)):
            response = TestClient(app).get("/api/shows/tmdb/discover")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["id"] == 5
        assert body[0]["seeded_from"] == ["Attack on Titan"]
        tmdb_mock.get_recommendations.assert_not_called()
        tmdb_mock.get_trending.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_discover_falls_back_to_trending_when_watchlist_empty() -> None:
    """With no watching/completed shows, the feed is trending-only with empty seeded_from."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.services.cache import cache

    async def _session() -> AsyncMock:
        session = AsyncMock()
        seed_result = MagicMock()
        seed_result.scalars.return_value.all.return_value = []
        existing_result = MagicMock()
        existing_result.all.return_value = []
        session.execute = AsyncMock(side_effect=[seed_result, existing_result])
        yield session

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_trending = AsyncMock(
        return_value={
            "results": [
                {"id": 1, "media_type": "tv", "name": "Trending Show", "vote_average": 8.0},
                {"id": 2, "media_type": "person", "name": "Someone Famous"},
            ]
        }
    )

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with (
            patch.object(cache, "get", AsyncMock(return_value=None)),
            patch.object(cache, "set", AsyncMock()),
        ):
            response = TestClient(app).get("/api/shows/tmdb/discover")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["id"] == 1
        assert body[0]["seeded_from"] == []
        tmdb_mock.get_recommendations.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_discover_seeds_from_watchlist_and_excludes_library() -> None:
    """Recommendations are pulled per seed show; results already in the library are dropped."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.services.cache import cache

    seed_entry = _make_seed_entry(tmdb_id=100, title="Attack on Titan")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        seed_result = MagicMock()
        seed_result.scalars.return_value.all.return_value = [seed_entry]
        existing_result = MagicMock()
        # tmdb_id=2 is already in the library and must be excluded.
        existing_result.all.return_value = [(2, "tv")]
        session.execute = AsyncMock(side_effect=[seed_result, existing_result])
        yield session

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(
        return_value={
            "results": [
                {"id": 1, "name": "New Show", "vote_average": 9.0},
                {"id": 2, "name": "Already Owned", "vote_average": 7.0},
            ]
        }
    )
    tmdb_mock.get_trending = AsyncMock(return_value={"results": []})

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with (
            patch.object(cache, "get", AsyncMock(return_value=None)),
            patch.object(cache, "set", AsyncMock()) as mock_cache_set,
        ):
            response = TestClient(app).get("/api/shows/tmdb/discover")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["id"] == 1
        assert body[0]["seeded_from"] == ["Attack on Titan"]
        tmdb_mock.get_recommendations.assert_called_once_with(100, "tv")
        assert mock_cache_set.call_args.kwargs["ttl"] == 86_400
    finally:
        app.dependency_overrides.clear()


def test_discover_accumulates_seeded_from_across_seeds() -> None:
    """The same recommendation from two seed shows appears once with both titles."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.services.cache import cache

    seed_a = _make_seed_entry(tmdb_id=100, title="Show A")
    seed_b = _make_seed_entry(tmdb_id=200, title="Show B")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        seed_result = MagicMock()
        seed_result.scalars.return_value.all.return_value = [seed_a, seed_b]
        existing_result = MagicMock()
        existing_result.all.return_value = []
        session.execute = AsyncMock(side_effect=[seed_result, existing_result])
        yield session

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(
        return_value={"results": [{"id": 1, "name": "Shared Rec", "vote_average": 8.0}]}
    )
    tmdb_mock.get_trending = AsyncMock(return_value={"results": []})

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with (
            patch.object(cache, "get", AsyncMock(return_value=None)),
            patch.object(cache, "set", AsyncMock()),
        ):
            response = TestClient(app).get("/api/shows/tmdb/discover")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert sorted(body[0]["seeded_from"]) == ["Show A", "Show B"]
    finally:
        app.dependency_overrides.clear()


def test_discover_respects_limit() -> None:
    """The response never exceeds the requested limit."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.services.cache import cache

    seed_entry = _make_seed_entry(tmdb_id=100, title="Seed Show")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        seed_result = MagicMock()
        seed_result.scalars.return_value.all.return_value = [seed_entry]
        existing_result = MagicMock()
        existing_result.all.return_value = []
        session.execute = AsyncMock(side_effect=[seed_result, existing_result])
        yield session

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(
        return_value={
            "results": [{"id": i, "name": f"Show {i}", "vote_average": 5.0} for i in range(5)]
        }
    )

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with (
            patch.object(cache, "get", AsyncMock(return_value=None)),
            patch.object(cache, "set", AsyncMock()),
        ):
            response = TestClient(app).get("/api/shows/tmdb/discover?limit=2")
        assert response.status_code == 200
        assert len(response.json()) == 2
    finally:
        app.dependency_overrides.clear()


def test_discover_falls_back_to_trending_when_recommendations_fail() -> None:
    """If every seed show's recommendations call fails, trending still fills the feed."""
    import httpx2 as httpx

    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.services.cache import cache

    seed_entry = _make_seed_entry(tmdb_id=100, title="Seed Show")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        seed_result = MagicMock()
        seed_result.scalars.return_value.all.return_value = [seed_entry]
        existing_result = MagicMock()
        existing_result.all.return_value = []
        session.execute = AsyncMock(side_effect=[seed_result, existing_result])
        yield session

    req = httpx.Request("GET", "https://api.themoviedb.org/3/tv/100/recommendations")
    error = httpx.HTTPStatusError(
        "429 Too Many Requests", request=req, response=httpx.Response(429)
    )
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(side_effect=error)
    tmdb_mock.get_trending = AsyncMock(
        return_value={"results": [{"id": 1, "media_type": "tv", "name": "Trending Show"}]}
    )

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with (
            patch.object(cache, "get", AsyncMock(return_value=None)),
            patch.object(cache, "set", AsyncMock()),
        ):
            response = TestClient(app).get("/api/shows/tmdb/discover")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["id"] == 1
        assert body[0]["seeded_from"] == []
    finally:
        app.dependency_overrides.clear()


def test_discover_sorts_by_seeded_count_then_rating() -> None:
    """Results are ranked by how many seed shows recommended them, then rating."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.services.cache import cache

    seed_a = _make_seed_entry(tmdb_id=100, title="Show A")
    seed_b = _make_seed_entry(tmdb_id=200, title="Show B")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        seed_result = MagicMock()
        seed_result.scalars.return_value.all.return_value = [seed_a, seed_b]
        existing_result = MagicMock()
        existing_result.all.return_value = []
        session.execute = AsyncMock(side_effect=[seed_result, existing_result])
        yield session

    def _recommendations(tmdb_id: int, _media_type: str) -> dict:
        if tmdb_id == 100:
            return {
                "results": [
                    # Recommended by only one seed, but the highest rating overall —
                    # must still rank below the double-seeded item.
                    {"id": 1, "name": "High Rated Single Seed", "vote_average": 9.5},
                    {"id": 2, "name": "Shared Rec Low", "vote_average": 6.0},
                ]
            }
        return {"results": [{"id": 2, "name": "Shared Rec Low", "vote_average": 6.0}]}

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(side_effect=_recommendations)
    tmdb_mock.get_trending = AsyncMock(return_value={"results": []})

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with (
            patch.object(cache, "get", AsyncMock(return_value=None)),
            patch.object(cache, "set", AsyncMock()),
        ):
            response = TestClient(app).get("/api/shows/tmdb/discover")
        assert response.status_code == 200
        body = response.json()
        assert [r["id"] for r in body] == [2, 1]
        assert len(body[0]["seeded_from"]) == 2
        assert len(body[1]["seeded_from"]) == 1
    finally:
        app.dependency_overrides.clear()


# --- Characterization tests for the remaining discover branches (pin pre-refactor behaviour) ---


def _discover_call(
    *,
    seeds: list[MagicMock],
    existing: list[tuple[int, str]],
    tmdb_mock: AsyncMock,
    query: str = "",
) -> tuple[object, AsyncMock]:
    """Run GET /tmdb/discover with a cold cache; return (response, cache.set mock)."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.services.cache import cache

    async def _session() -> AsyncMock:
        session = AsyncMock()
        seed_result = MagicMock()
        seed_result.scalars.return_value.all.return_value = seeds
        existing_result = MagicMock()
        existing_result.all.return_value = existing
        session.execute = AsyncMock(side_effect=[seed_result, existing_result])
        yield session

    cache_set = AsyncMock()
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with (
            patch.object(cache, "get", AsyncMock(return_value=None)),
            patch.object(cache, "set", cache_set),
        ):
            response = TestClient(app).get(f"/api/shows/tmdb/discover{query}")
    finally:
        app.dependency_overrides.clear()
    return response, cache_set


def test_discover_skips_non_tv_movie_seed_and_calls_tmdb_with_expected_args() -> None:
    """A non-tv/movie seed is skipped; others call get_recommendations(id, type)."""
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(return_value={"results": [{"id": 7, "name": "R"}]})
    tmdb_mock.get_trending = AsyncMock(return_value={"results": []})
    seeds = [
        _make_seed_entry(tmdb_id=1, media_type="person", title="P"),
        _make_seed_entry(tmdb_id=2, media_type="movie", title="M"),
    ]
    response, _ = _discover_call(seeds=seeds, existing=[], tmdb_mock=tmdb_mock)
    assert response.status_code == 200
    tmdb_mock.get_recommendations.assert_awaited_once_with(2, "movie")
    tmdb_mock.get_trending.assert_awaited_once_with(media_type="multi", time_window="week")
    assert [(r["id"], r["media_type"]) for r in response.json()] == [(7, "movie")]


def test_discover_value_error_from_recommendations_is_skipped() -> None:
    """ValueError (e.g. bad TMDB payload) on one seed is logged and the next seed still runs."""
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(
        side_effect=[ValueError("bad"), {"results": [{"id": 9, "name": "Ok"}]}]
    )
    tmdb_mock.get_trending = AsyncMock(return_value={"results": []})
    seeds = [_make_seed_entry(tmdb_id=1, title="A"), _make_seed_entry(tmdb_id=2, title="B")]
    response, _ = _discover_call(seeds=seeds, existing=[], tmdb_mock=tmdb_mock)
    assert response.status_code == 200
    assert [(r["id"], r["seeded_from"]) for r in response.json()] == [(9, ["B"])]


def test_discover_per_show_limit_truncates_recommendations() -> None:
    """Only the first 10 recommendations of each seed are considered."""
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(
        return_value={"results": [{"id": i, "name": f"R{i}"} for i in range(1, 16)]}
    )
    tmdb_mock.get_trending = AsyncMock(return_value={"results": []})
    response, _ = _discover_call(
        seeds=[_make_seed_entry(tmdb_id=1)], existing=[], tmdb_mock=tmdb_mock
    )
    assert sorted(r["id"] for r in response.json()) == list(range(1, 11))


def test_discover_trending_failure_returns_seeded_only() -> None:
    """If the trending fallback fails, the seeded results are still returned and cached."""
    import httpx2 as httpx

    req = httpx.Request("GET", "https://api.themoviedb.org/3/trending/all/week")
    error = httpx.HTTPStatusError("500", request=req, response=httpx.Response(500))
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(return_value={"results": [{"id": 4, "name": "S"}]})
    tmdb_mock.get_trending = AsyncMock(side_effect=error)
    response, cache_set = _discover_call(
        seeds=[_make_seed_entry(tmdb_id=1, title="Seed")], existing=[], tmdb_mock=tmdb_mock
    )
    assert response.status_code == 200
    assert [r["id"] for r in response.json()] == [4]
    cache_set.assert_awaited_once()


def test_discover_trending_value_error_returns_seeded_only() -> None:
    """ValueError from trending is swallowed the same way as an HTTP error."""
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(return_value={"results": []})
    tmdb_mock.get_trending = AsyncMock(side_effect=ValueError("bad"))
    response, _ = _discover_call(
        seeds=[_make_seed_entry(tmdb_id=1)], existing=[], tmdb_mock=tmdb_mock
    )
    assert response.status_code == 200
    assert response.json() == []


def test_discover_trending_dedupes_and_stops_at_limit() -> None:
    """Trending skips library items, already-seeded items and non-tv/movie types, up to limit."""
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(return_value={"results": [{"id": 1, "name": "Seed"}]})
    tmdb_mock.get_trending = AsyncMock(
        return_value={
            "results": [
                {"id": 1, "media_type": "tv"},  # already seeded
                {"id": 2, "media_type": "tv"},  # in library
                {"id": 3, "media_type": "person"},  # wrong type
                {"id": 4, "media_type": "movie"},
                {"id": 5, "media_type": "tv"},
                {"id": 6, "media_type": "tv"},
            ]
        }
    )
    response, _ = _discover_call(
        seeds=[_make_seed_entry(tmdb_id=10)],
        existing=[(2, "tv")],
        tmdb_mock=tmdb_mock,
        query="?limit=3",
    )
    assert [(r["id"], r["media_type"]) for r in response.json()] == [
        (1, "tv"),
        (4, "movie"),
        (5, "tv"),
    ]


def test_discover_trending_not_called_when_seeded_fills_limit() -> None:
    """With enough seeded results to reach the limit, trending is never requested."""
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(
        return_value={"results": [{"id": 1}, {"id": 2}, {"id": 3}]}
    )
    tmdb_mock.get_trending = AsyncMock(return_value={"results": []})
    response, _ = _discover_call(
        seeds=[_make_seed_entry(tmdb_id=10)], existing=[], tmdb_mock=tmdb_mock, query="?limit=2"
    )
    assert len(response.json()) == 2
    tmdb_mock.get_trending.assert_not_called()


def test_discover_caches_result_with_key_label_and_ttl() -> None:
    """The assembled feed is cached under the seed-set key with the 24h discover TTL."""
    from jidou.services.cache import cache

    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(return_value={"results": [{"id": 1, "name": "X"}]})
    tmdb_mock.get_trending = AsyncMock(return_value={"results": []})
    seeds = [
        _make_seed_entry(tmdb_id=200, media_type="movie", title="B"),
        _make_seed_entry(tmdb_id=100, media_type="tv", title="A"),
    ]
    response, cache_set = _discover_call(
        seeds=seeds, existing=[], tmdb_mock=tmdb_mock, query="?limit=7"
    )
    assert response.status_code == 200
    expected_key = cache.make_key("discover:100:tv,200:movie")
    cache_set.assert_awaited_once()
    args, kwargs = cache_set.await_args
    assert args[0] == expected_key
    assert sorted((r["id"], r["media_type"]) for r in args[1]) == [(1, "movie"), (1, "tv")]
    assert kwargs == {"label": "discover", "ttl": 86_400}


# ---------------------------------------------------------------------------
# GET /api/shows/{show_id}/similar
# ---------------------------------------------------------------------------


def _similar_session(
    *,
    show: MagicMock | None,
    library: list[tuple[int, str]] | None = None,
    settings: dict[str, object] | None = None,
) -> type[AsyncMock]:
    """Dependency override for the /similar endpoint.

    ``execute`` yields the show lookup then the library ``(tmdb_id, media_type)``
    rows; ``get`` backs the ``settings_service`` accessors, returning a row with
    ``.value`` for keys in *settings* and ``None`` (→ default) otherwise.
    """
    rows: dict[str, object] = settings or {}

    async def _mock_session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        library_result = MagicMock()
        library_result.all.return_value = library or []
        session.execute = AsyncMock(side_effect=[show_result, library_result])

        async def _get(_model: object, key: str) -> object | None:
            if key in rows:
                row = MagicMock()
                row.value = rows[key]
                return row
            return None

        session.get = AsyncMock(side_effect=_get)
        yield session

    return _mock_session  # type: ignore[return-value]


def test_similar_merges_recommendations_and_similar_dedups_and_drops_self() -> None:
    """Recommendations come first, /similar fills in, the show itself and dupes drop."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.services.cache import cache

    show = _make_show(id=1, tmdb_id=100, media_type="tv")
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(
        return_value={
            "results": [
                {"id": 1, "name": "Rec A", "vote_average": 8.0},
                {"id": 100, "name": "The Show Itself"},
                {"id": 2, "name": "Shared"},
            ]
        }
    )
    tmdb_mock.get_similar = AsyncMock(
        return_value={"results": [{"id": 2, "name": "Shared (dupe)"}, {"id": 3, "name": "Sim C"}]}
    )

    app.dependency_overrides[get_session] = _similar_session(show=show)
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with (
            patch.object(cache, "get", AsyncMock(return_value=None)),
            patch.object(cache, "set", AsyncMock()) as mock_set,
        ):
            response = TestClient(app).get("/api/shows/1/similar")
        assert response.status_code == 200
        assert [r["id"] for r in response.json()] == [1, 2, 3]
        tmdb_mock.get_recommendations.assert_awaited_once_with(100, "tv")
        tmdb_mock.get_similar.assert_awaited_once_with(100, "tv")
        assert mock_set.call_args.kwargs["ttl"] == 86_400
    finally:
        app.dependency_overrides.clear()


def test_similar_returns_empty_and_skips_tmdb_when_disabled() -> None:
    """With similar_titles_enabled=False the endpoint short-circuits to []."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.services.settings_service import SIMILAR_TITLES_ENABLED

    show = _make_show(id=1, tmdb_id=100)
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(return_value={"results": [{"id": 1}]})

    app.dependency_overrides[get_session] = _similar_session(
        show=show, settings={SIMILAR_TITLES_ENABLED: False}
    )
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        response = TestClient(app).get("/api/shows/1/similar")
        assert response.status_code == 200
        assert response.json() == []
        tmdb_mock.get_recommendations.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_similar_excludes_titles_not_in_library_when_configured() -> None:
    """similar_titles_include_external=False keeps only library members."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.services.cache import cache
    from jidou.services.settings_service import SIMILAR_TITLES_INCLUDE_EXTERNAL

    show = _make_show(id=1, tmdb_id=100, media_type="tv")
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(
        return_value={"results": [{"id": 1}, {"id": 2}, {"id": 3}]}
    )
    tmdb_mock.get_similar = AsyncMock(return_value={"results": []})

    app.dependency_overrides[get_session] = _similar_session(
        show=show,
        library=[(2, "tv")],
        settings={SIMILAR_TITLES_INCLUDE_EXTERNAL: False},
    )
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with (
            patch.object(cache, "get", AsyncMock(return_value=None)),
            patch.object(cache, "set", AsyncMock()),
        ):
            response = TestClient(app).get("/api/shows/1/similar")
        assert response.status_code == 200
        assert [r["id"] for r in response.json()] == [2]
    finally:
        app.dependency_overrides.clear()


def test_similar_caps_results_to_configured_count() -> None:
    """The merged list is truncated to similar_titles_count."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.services.cache import cache
    from jidou.services.settings_service import SIMILAR_TITLES_COUNT

    show = _make_show(id=1, tmdb_id=100, media_type="tv")
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(
        return_value={"results": [{"id": 1}, {"id": 2}, {"id": 3}, {"id": 4}]}
    )
    tmdb_mock.get_similar = AsyncMock(return_value={"results": []})

    app.dependency_overrides[get_session] = _similar_session(
        show=show, settings={SIMILAR_TITLES_COUNT: 2}
    )
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with (
            patch.object(cache, "get", AsyncMock(return_value=None)),
            patch.object(cache, "set", AsyncMock()),
        ):
            response = TestClient(app).get("/api/shows/1/similar")
        assert response.status_code == 200
        assert [r["id"] for r in response.json()] == [1, 2]
    finally:
        app.dependency_overrides.clear()


def test_similar_cache_hit_skips_tmdb() -> None:
    """A warm assembled-list cache entry is returned without hitting TMDB."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.services.cache import cache

    show = _make_show(id=1, tmdb_id=100, media_type="tv")
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(return_value={"results": []})

    app.dependency_overrides[get_session] = _similar_session(show=show)
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        cached = [{"id": 9, "media_type": "tv", "name": "Cached"}]
        with patch.object(cache, "get", AsyncMock(return_value=cached)):
            response = TestClient(app).get("/api/shows/1/similar")
        assert response.status_code == 200
        assert [r["id"] for r in response.json()] == [9]
        tmdb_mock.get_recommendations.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_similar_cache_key_includes_tmdb_id() -> None:
    """The cache key carries the show's tmdb_id so a rematch can't serve stale titles."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.services.cache import cache

    show = _make_show(id=1, tmdb_id=100, media_type="tv")
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(return_value={"results": [{"id": 5}]})
    tmdb_mock.get_similar = AsyncMock(return_value={"results": []})

    app.dependency_overrides[get_session] = _similar_session(show=show)
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with (
            patch.object(cache, "make_key", side_effect=lambda raw: raw) as mock_make_key,
            patch.object(cache, "get", AsyncMock(return_value=None)),
            patch.object(cache, "set", AsyncMock()),
        ):
            response = TestClient(app).get("/api/shows/1/similar")
        assert response.status_code == 200
        raw_key = mock_make_key.call_args.args[0]
        assert raw_key == "similar:1:100:12:1"
    finally:
        app.dependency_overrides.clear()


def test_similar_does_not_cache_empty_result_from_tmdb_failure() -> None:
    """When both TMDB calls fail the endpoint returns [] but does not poison the cache."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session
    from jidou.services.cache import cache

    show = _make_show(id=1, tmdb_id=100, media_type="tv")
    tmdb_mock = _make_tmdb_mock()
    tmdb_mock.get_recommendations = AsyncMock(side_effect=ValueError("boom"))
    tmdb_mock.get_similar = AsyncMock(side_effect=ValueError("boom"))

    app.dependency_overrides[get_session] = _similar_session(show=show)
    app.dependency_overrides[get_tmdb] = lambda: tmdb_mock
    try:
        with (
            patch.object(cache, "get", AsyncMock(return_value=None)),
            patch.object(cache, "set", AsyncMock()) as mock_set,
        ):
            response = TestClient(app).get("/api/shows/1/similar")
        assert response.status_code == 200
        assert response.json() == []
        mock_set.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_similar_returns_404_for_unknown_show() -> None:
    """A missing show id yields 404 before any settings or TMDB work."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _similar_session(show=None)
    try:
        response = TestClient(app).get("/api/shows/9999/similar")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# POST /api/shows/{show_id}/scan-local-files
# ---------------------------------------------------------------------------


def test_scan_show_local_files_returns_404_when_show_missing() -> None:
    """Returns 404 when the show does not exist."""
    from jidou.api.dependencies import get_llm_service
    from jidou.database import get_session

    async def _session() -> AsyncMock:
        session = AsyncMock()
        no_hit = MagicMock()
        no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=no_hit)
        yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_llm_service] = lambda: AsyncMock()
    try:
        response = TestClient(app).post("/api/shows/9999/scan-local-files")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_files_returns_422_when_no_local_path() -> None:
    """Returns 422 when the show has no local_path configured."""
    from jidou.api.dependencies import get_llm_service
    from jidou.database import get_session

    show = _make_show(id=1, local_path=None)

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        session.execute = AsyncMock(return_value=show_result)
        yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_llm_service] = lambda: AsyncMock()
    try:
        response = TestClient(app).post("/api/shows/1/scan-local-files")
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()


def _linked_row(local_path: str) -> MagicMock:
    """A synthetic-import row already linking *local_path* to an episode."""
    row = MagicMock()
    row.id = 5
    row.show_id = 1
    row.episode_id = 10
    row.local_path = local_path
    row.remote_path = f"synthetic-import://{local_path}"
    return row


def test_scan_show_local_files_skips_already_imported_paths(tmp_path: Path) -> None:
    """A file whose exact path is already recorded on a DownloadedFile is omitted."""
    from jidou.api.dependencies import get_llm_service
    from jidou.database import get_session

    show = _make_show(id=1, local_path=str(tmp_path))
    show.episode_group_map = None
    real_file = tmp_path / "Show - 01.mkv"
    real_file.write_text("data")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        session.get = AsyncMock(return_value=show)
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.scalars.return_value.all.return_value = [_linked_row(str(real_file))]
        reconcile_result = MagicMock()
        reconcile_result.scalars.return_value.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, reconcile_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_llm_service] = lambda: AsyncMock()
    try:
        with patch(
            "jidou.api.routes.show_local_files.match_entry_to_episode",
            AsyncMock(side_effect=AssertionError("should not be reached")),
        ):
            response = TestClient(app).post("/api/shows/1/scan-local-files")
        assert response.status_code == 200
        assert response.json() == []
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_files_returns_matched_status_for_untracked_episode(
    tmp_path: Path,
) -> None:
    """A file resolving to an untracked episode is returned with status='matched'."""
    from jidou.api.dependencies import get_llm_service
    from jidou.database import get_session

    show = _make_show(id=1, local_path=str(tmp_path))
    show.episode_group_map = None
    (tmp_path / "Show.S01E01.mkv").write_text("data")

    ep = _make_episode(id=10, show_id=1)
    ep.file_tracked = False
    ep.season_number = 1
    ep.episode_number = 1
    ep.name = "Pilot"

    async def _session() -> AsyncMock:
        session = AsyncMock()
        session.get = AsyncMock(return_value=show)
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.all.return_value = []
        reconcile_result = MagicMock()
        reconcile_result.scalars.return_value.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, reconcile_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_llm_service] = lambda: AsyncMock()
    try:
        with patch(
            "jidou.api.routes.show_local_files.match_entry_to_episode",
            AsyncMock(return_value=(ep, 1, 1)),
        ):
            response = TestClient(app).post("/api/shows/1/scan-local-files")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["status"] == "matched"
        assert body[0]["episode"]["id"] == 10
        assert body[0]["season"] == 1
        assert body[0]["episode_number"] == 1
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_files_returns_conflict_status_for_tracked_episode(
    tmp_path: Path,
) -> None:
    """A file resolving to an already-tracked episode is returned with status='conflict'."""
    from jidou.api.dependencies import get_llm_service
    from jidou.database import get_session

    show = _make_show(id=1, local_path=str(tmp_path))
    show.episode_group_map = None
    (tmp_path / "Show.S01E01.mkv").write_text("data")

    ep = _make_episode(id=10, show_id=1)
    ep.file_tracked = True
    ep.season_number = 1
    ep.episode_number = 1
    ep.name = "Pilot"

    async def _session() -> AsyncMock:
        session = AsyncMock()
        session.get = AsyncMock(return_value=show)
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.all.return_value = []
        reconcile_result = MagicMock()
        reconcile_result.scalars.return_value.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, reconcile_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_llm_service] = lambda: AsyncMock()
    try:
        with patch(
            "jidou.api.routes.show_local_files.match_entry_to_episode",
            AsyncMock(return_value=(ep, 1, 1)),
        ):
            response = TestClient(app).post("/api/shows/1/scan-local-files")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["status"] == "conflict"
        assert body[0]["episode"]["id"] == 10
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_files_returns_unmatched_status_when_no_episode_found(
    tmp_path: Path,
) -> None:
    """A file that resolves to no episode is returned with status='unmatched'."""
    from jidou.api.dependencies import get_llm_service
    from jidou.database import get_session

    show = _make_show(id=1, local_path=str(tmp_path))
    show.episode_group_map = None
    (tmp_path / "Show - Extras.mkv").write_text("data")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        session.get = AsyncMock(return_value=show)
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.all.return_value = []
        reconcile_result = MagicMock()
        reconcile_result.scalars.return_value.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, reconcile_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_llm_service] = lambda: AsyncMock()
    try:
        with patch(
            "jidou.api.routes.show_local_files.match_entry_to_episode",
            AsyncMock(return_value=(None, None, None)),
        ):
            response = TestClient(app).post("/api/shows/1/scan-local-files")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["status"] == "unmatched"
        assert body[0]["episode"] is None
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_files_marks_second_duplicate_match_as_conflict(tmp_path: Path) -> None:
    """Two files resolving to the same untracked episode: only the first is 'matched'."""
    from jidou.api.dependencies import get_llm_service
    from jidou.database import get_session

    show = _make_show(id=1, local_path=str(tmp_path))
    show.episode_group_map = None
    (tmp_path / "Show.S01E01.mkv").write_text("data")
    (tmp_path / "Show.S01E01.duplicate.mkv").write_text("data")

    ep = _make_episode(id=10, show_id=1)
    ep.file_tracked = False
    ep.season_number = 1
    ep.episode_number = 1
    ep.name = "Pilot"

    async def _session() -> AsyncMock:
        session = AsyncMock()
        session.get = AsyncMock(return_value=show)
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.all.return_value = []
        reconcile_result = MagicMock()
        reconcile_result.scalars.return_value.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, reconcile_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_llm_service] = lambda: AsyncMock()
    try:
        with patch(
            "jidou.api.routes.show_local_files.match_entry_to_episode",
            AsyncMock(return_value=(ep, 1, 1)),
        ):
            response = TestClient(app).post("/api/shows/1/scan-local-files")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 2
        # scan_show_directory sorts by path, so "Show.S01E01.duplicate.mkv"
        # sorts before "Show.S01E01.mkv" (dot < nothing at that position) —
        # assert by content rather than assuming a fixed order.
        statuses = sorted(row["status"] for row in body)
        assert statuses == ["conflict", "matched"]
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_files_skips_already_imported_path_across_styles(
    tmp_path: Path,
) -> None:
    """The already-imported skip check matches across Windows- vs POSIX-style paths."""
    from jidou.api.dependencies import get_llm_service
    from jidou.database import get_session

    show = _make_show(id=1, local_path=str(tmp_path))
    show.episode_group_map = None
    (tmp_path / "Season 01").mkdir()
    real_file = tmp_path / "Season 01" / "Show - 01.mkv"
    real_file.write_text("data")

    # Same show/season/filename, but recorded via an old Windows-style bulk
    # import path with a completely different root than the live container path.
    windows_style_existing = r"Z:\anime tv\Show\Season 01\Show - 01.mkv"

    async def _session() -> AsyncMock:
        session = AsyncMock()
        session.get = AsyncMock(return_value=show)
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.scalars.return_value.all.return_value = [
            _linked_row(windows_style_existing)
        ]
        reconcile_result = MagicMock()
        reconcile_result.scalars.return_value.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, reconcile_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_llm_service] = lambda: AsyncMock()
    try:
        with patch(
            "jidou.api.routes.show_local_files.match_entry_to_episode",
            AsyncMock(side_effect=AssertionError("should not be reached")),
        ):
            response = TestClient(app).post("/api/shows/1/scan-local-files")
        assert response.status_code == 200
        assert response.json() == []
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_files_skips_already_imported_path_with_literal_percent(
    tmp_path: Path,
) -> None:
    """A literal '%' in a filename doesn't break the already-imported dedup check.

    Regression test: encode_path_bytes (path_transport) always escapes a
    literal '%' to '%25' so decode_path_bytes stays unambiguous. Bulk
    path-import must apply the same encoding to its own raw_path, or a file
    already tracked via bulk import (stored unencoded) would compare unequal
    against this scan's freshly-encoded raw_path and be reported as a fresh,
    untracked candidate instead of being skipped.
    """
    from jidou.api.dependencies import get_llm_service
    from jidou.database import get_session
    from jidou.services.path_transport import encode_path_bytes

    show = _make_show(id=1, local_path=str(tmp_path))
    show.episode_group_map = None
    real_file = tmp_path / "100% Complete.S01E01.mkv"
    real_file.write_text("data")

    # Simulates a row created by bulk path-import: parse_line now also runs
    # its raw_path through encode_path_bytes, so this is what's actually
    # stored — a literal '%' bulk-imported filename comes out escaped too.
    existing_local_path = encode_path_bytes(str(real_file))
    assert "%25" in existing_local_path  # sanity: the literal '%' really is escaped

    async def _session() -> AsyncMock:
        session = AsyncMock()
        session.get = AsyncMock(return_value=show)
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.scalars.return_value.all.return_value = [_linked_row(existing_local_path)]
        reconcile_result = MagicMock()
        reconcile_result.scalars.return_value.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, reconcile_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_llm_service] = lambda: AsyncMock()
    try:
        with patch(
            "jidou.api.routes.show_local_files.match_entry_to_episode",
            AsyncMock(side_effect=AssertionError("should not be reached")),
        ):
            response = TestClient(app).post("/api/shows/1/scan-local-files")
        assert response.status_code == 200
        assert response.json() == []
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_files_filename_is_human_readable_display_form(
    tmp_path: Path,
) -> None:
    """The response's `filename` is display-decoded even though `path` stays encoded.

    `path` must stay byte-exact (encode_path_bytes output) so a subsequent
    link-file call resolves to the real file; `filename` is for display and
    should read naturally instead of showing raw %-escapes to the user.
    """
    from jidou.api.dependencies import get_llm_service
    from jidou.database import get_session

    show = _make_show(id=1, local_path=str(tmp_path))
    show.episode_group_map = None
    (tmp_path / "100% Complete.S01E01.mkv").write_text("data")

    ep = _make_episode(id=10, show_id=1)
    ep.file_tracked = False
    ep.season_number = 1
    ep.episode_number = 1
    ep.name = "Pilot"

    async def _session() -> AsyncMock:
        session = AsyncMock()
        session.get = AsyncMock(return_value=show)
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.all.return_value = []
        reconcile_result = MagicMock()
        reconcile_result.scalars.return_value.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, reconcile_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_llm_service] = lambda: AsyncMock()
    try:
        with patch(
            "jidou.api.routes.show_local_files.match_entry_to_episode",
            AsyncMock(return_value=(ep, 1, 1)),
        ):
            response = TestClient(app).post("/api/shows/1/scan-local-files")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        # Display form reads naturally...
        assert body[0]["filename"] == "100% Complete.S01E01.mkv"
        # ...while the transport form stays escaped, byte-exact for link-file.
        assert "%25" in body[0]["path"]
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_files_runs_directory_walk_off_the_event_loop(tmp_path: Path) -> None:
    """scan_show_directory is offloaded via asyncio.to_thread, not called inline."""
    from jidou.api.dependencies import get_llm_service
    from jidou.database import get_session

    show = _make_show(id=1, local_path=str(tmp_path))
    show.episode_group_map = None

    async def _session() -> AsyncMock:
        session = AsyncMock()
        session.get = AsyncMock(return_value=show)
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.all.return_value = []
        reconcile_result = MagicMock()
        reconcile_result.scalars.return_value.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, reconcile_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_llm_service] = lambda: AsyncMock()
    try:
        with patch(
            "jidou.api.routes.show_local_files.asyncio.to_thread", AsyncMock(return_value=[])
        ) as mock_to_thread:
            response = TestClient(app).post("/api/shows/1/scan-local-files")
        assert response.status_code == 200
        # First positional arg is the function being offloaded.
        offloaded = [call.args[0].__name__ for call in mock_to_thread.call_args_list]
        assert offloaded.count("scan_show_directory") == 1
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_files_marks_vanished_row_missing(tmp_path: Path) -> None:
    """A prior DownloadedFile row whose local_path no longer exists is flagged missing.

    Regression test for stale "pick existing file" picker entries: renaming a
    file outside the app used to leave its downloaded_files row pointing at a
    dead path forever. Scan Local Files now reconciles this before returning
    its proposals.
    """
    from jidou.api.dependencies import get_llm_service
    from jidou.database import get_session
    from jidou.models.downloaded_file import FileStatus

    show = _make_show(id=1, local_path=str(tmp_path))
    show.episode_group_map = None

    stale_row = MagicMock()
    stale_row.local_path = str(tmp_path / "renamed-away.mkv")
    stale_row.status = FileStatus.UNMATCHED
    stale_row.episode_id = None

    async def _session() -> AsyncMock:
        session = AsyncMock()
        session.get = AsyncMock(return_value=show)
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        reconcile_result = MagicMock()
        reconcile_result.scalars.return_value.all.return_value = [stale_row]
        existing_result = MagicMock()
        existing_result.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, reconcile_result, existing_result])
        session.commit = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_llm_service] = lambda: AsyncMock()
    try:
        response = TestClient(app).post("/api/shows/1/scan-local-files")
        assert response.status_code == 200
        assert stale_row.status == FileStatus.MISSING
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# POST /api/shows/{show_id}/scan-local-movie-file
# ---------------------------------------------------------------------------


def test_scan_show_local_movie_file_returns_404_when_show_missing() -> None:
    """Returns 404 when the show does not exist."""
    from jidou.database import get_session

    async def _session() -> AsyncMock:
        session = AsyncMock()
        no_hit = MagicMock()
        no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=no_hit)
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/9999/scan-local-movie-file")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_movie_file_returns_422_when_not_a_movie() -> None:
    """Returns 422 when the show's content type isn't 'movie'."""
    from jidou.database import get_session

    show = _make_show(id=1, media_type="tv", local_path="/media/show")
    show.content_type = "tv"

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        session.execute = AsyncMock(return_value=show_result)
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/1/scan-local-movie-file")
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_movie_file_returns_422_when_no_local_path() -> None:
    """Returns 422 when the movie has no local_path configured."""
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie", local_path=None)
    show.content_type = "movie"

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        session.execute = AsyncMock(return_value=show_result)
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/1/scan-local-movie-file")
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_movie_file_skips_already_imported_paths(tmp_path: Path) -> None:
    """A file whose exact path is already recorded on a DownloadedFile is omitted."""
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie", local_path=str(tmp_path))
    show.content_type = "movie"
    real_file = tmp_path / "Movie.2020.mkv"
    real_file.write_text("data")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.all.return_value = [(1, str(real_file))]
        session.execute = AsyncMock(side_effect=[show_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/1/scan-local-movie-file")
        assert response.status_code == 200
        assert response.json() == []
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_movie_file_returns_matched_status_when_untracked(
    tmp_path: Path,
) -> None:
    """A file found for a movie with no linked file yet is 'matched'."""
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie", local_path=str(tmp_path))
    show.content_type = "movie"
    (tmp_path / "Movie.2020.mkv").write_text("data")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/1/scan-local-movie-file")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["status"] == "matched"
        assert body[0]["episode"] is None
        assert body[0]["season"] is None
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_movie_file_returns_conflict_when_already_linked(
    tmp_path: Path,
) -> None:
    """A file found for a movie that already has a linked file is 'conflict'."""
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie", local_path=str(tmp_path))
    show.content_type = "movie"
    (tmp_path / "Movie.2020.mkv").write_text("data")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        # An existing linked file at a different path — doesn't match this
        # scan's file by path_comparison_key, but its mere presence marks
        # the movie as already tracked.
        existing_result = MagicMock()
        existing_result.all.return_value = [(1, str(tmp_path / "other-file.mkv"))]
        session.execute = AsyncMock(side_effect=[show_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/1/scan-local-movie-file")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["status"] == "conflict"
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_movie_file_replace_true_returns_matched_despite_existing_link(
    tmp_path: Path,
) -> None:
    """replace=true marks untracked files 'matched' even though this movie already has one.

    Used by the Fix Match flow, which intends to swap the existing link out —
    unlike the plain add flow (replace defaults False), it shouldn't block
    the user from seeing candidates just because a link already exists.
    """
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie", local_path=str(tmp_path))
    show.content_type = "movie"
    (tmp_path / "Movie.2020.mkv").write_text("data")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.all.return_value = [(1, str(tmp_path / "other-file.mkv"))]
        session.execute = AsyncMock(side_effect=[show_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/1/scan-local-movie-file?replace=true")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["status"] == "matched"
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_movie_file_marks_every_untracked_file_as_matched(
    tmp_path: Path,
) -> None:
    """All untracked files found in the same scan are 'matched', not just the first.

    Regression test: local_path is typically the shared movies root, so a
    flat library routinely surfaces several other untracked titles in the
    same scan alongside this movie's own file. Marking only the first as
    linkable (the old per-movie-exclusive-directory behavior) would make it
    impossible to link anything but whichever title happens to sort first.
    """
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie", local_path=str(tmp_path))
    show.content_type = "movie"
    (tmp_path / "Movie One.2020.mkv").write_text("data")
    (tmp_path / "Movie Two.2019.mkv").write_text("data")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/1/scan-local-movie-file")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 2
        assert all(row["status"] == "matched" for row in body)
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_movie_file_excludes_files_linked_to_other_shows(
    tmp_path: Path,
) -> None:
    """A file already linked to a DIFFERENT movie is omitted, not offered as a candidate.

    local_path is typically the shared movies root (see resolve_show_local_path),
    so a naive show_id-scoped exclusion would offer up every other already-
    tracked movie in that shared directory as a false candidate.
    """
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie", local_path=str(tmp_path))
    show.content_type = "movie"
    other_movie_file = tmp_path / "Other Movie.2019.mkv"
    other_movie_file.write_text("data")
    (tmp_path / "This Movie.2020.mkv").write_text("data")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        # other_movie_file is linked to show_id=2, not this show (id=1).
        existing_result.all.return_value = [(2, str(other_movie_file))]
        session.execute = AsyncMock(side_effect=[show_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/1/scan-local-movie-file")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["filename"] == "This Movie.2020.mkv"
        assert body[0]["status"] == "matched"
    finally:
        app.dependency_overrides.clear()


def test_scan_show_local_movie_file_does_not_recurse_into_subdirectories(
    tmp_path: Path,
) -> None:
    """Files in subdirectories of local_path are not returned (non-recursive scan).

    local_path is typically the shared movies root, so recursing would pull
    in files belonging to other movies kept in their own subfolders.
    """
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie", local_path=str(tmp_path))
    show.content_type = "movie"
    (tmp_path / "Top Level Movie.2020.mkv").write_text("data")
    subdir = tmp_path / "Some Other Movie (2019)"
    subdir.mkdir()
    (subdir / "Some Other Movie.2019.mkv").write_text("data")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post("/api/shows/1/scan-local-movie-file")
        assert response.status_code == 200
        body = response.json()
        assert len(body) == 1
        assert body[0]["filename"] == "Top Level Movie.2020.mkv"
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# POST /api/shows/{show_id}/link-movie-file
# ---------------------------------------------------------------------------


def test_link_movie_file_returns_404_when_show_missing() -> None:
    """Returns 404 when the show does not exist."""
    from jidou.database import get_session

    async def _session() -> AsyncMock:
        session = AsyncMock()
        no_hit = MagicMock()
        no_hit.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=no_hit)
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/9999/link-movie-file",
            json={"path": "/media/movies/Movie/Movie.mkv"},
        )
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_link_movie_file_returns_422_when_not_a_movie() -> None:
    """Returns 422 when the show's content type isn't 'movie'."""
    from jidou.database import get_session

    show = _make_show(id=1, media_type="tv", local_path="/media/show")
    show.content_type = "tv"

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        session.execute = AsyncMock(return_value=show_result)
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/link-movie-file",
            json={"path": "/media/show/ep01.mkv"},
        )
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_link_movie_file_returns_422_when_no_local_path() -> None:
    """Returns 422 when the movie has no local_path configured."""
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie", local_path=None)
    show.content_type = "movie"

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        session.execute = AsyncMock(return_value=show_result)
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/link-movie-file",
            json={"path": "/media/movies/Movie/Movie.mkv"},
        )
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_link_movie_file_returns_422_when_already_linked(tmp_path: Path) -> None:
    """Returns 422 when the movie already has a linked DownloadedFile and replace is not set."""
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie", local_path=str(tmp_path))
    show.content_type = "movie"
    existing = _make_linked_file(show_id=1, raw_path=str(tmp_path / "Old.mkv"))

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.scalars.return_value.all.return_value = [existing]
        session.execute = AsyncMock(side_effect=[show_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/link-movie-file",
            json={"path": str(tmp_path / "Movie.mkv")},
        )
        assert response.status_code == 422
        assert "already has a linked file" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_link_movie_file_with_replace_unlinks_existing_file_then_links_new_one(
    tmp_path: Path,
) -> None:
    """replace=True unlinks the existing file's tracking fields instead of 422ing."""
    from jidou.database import get_session
    from jidou.models.downloaded_file import MatchedBy

    show = _make_show(id=1, media_type="movie", local_path=str(tmp_path))
    show.content_type = "movie"
    old_file = _make_linked_file(show_id=1, episode_id=None, raw_path=str(tmp_path / "Old.mkv"))
    old_file.matched_by = MatchedBy.MANUAL

    new_path = tmp_path / "New.mkv"
    new_path.write_text("data")
    raw_path = str(new_path)
    linked = _make_linked_file(show_id=1, episode_id=None, raw_path=raw_path)

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.scalars.return_value.all.return_value = [old_file]
        local_path_matches_result = MagicMock()
        local_path_matches_result.scalars.return_value.all.return_value = []
        dedup_result = MagicMock()
        dedup_result.scalar_one_or_none.return_value = None
        refetch_result = MagicMock()
        refetch_result.scalar_one.return_value = linked
        session.execute = AsyncMock(
            side_effect=[
                show_result,
                existing_result,
                local_path_matches_result,
                dedup_result,
                refetch_result,
            ]
        )
        nested_ctx = AsyncMock()
        nested_ctx.__aenter__.return_value = None
        nested_ctx.__aexit__.return_value = False
        session.begin_nested = MagicMock(return_value=nested_ctx)
        session.add = MagicMock()
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/link-movie-file",
            json={"path": raw_path, "replace": True},
        )
        assert response.status_code == 200
        assert old_file.show_id is None
        assert old_file.episode_id is None
        assert old_file.matched_by == MatchedBy.MANUAL
    finally:
        app.dependency_overrides.clear()


def test_link_movie_file_returns_422_when_path_does_not_exist(tmp_path: Path) -> None:
    """Returns 422 when the given path does not point to an existing file."""
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie", local_path=str(tmp_path))
    show.content_type = "movie"
    missing_path = str(tmp_path / "does-not-exist.mkv")

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.scalars.return_value.all.return_value = []
        session.execute = AsyncMock(side_effect=[show_result, existing_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/link-movie-file",
            json={"path": missing_path},
        )
        assert response.status_code == 422
        assert "No file exists" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("escape", ["outside_dir", "parent_traversal"])
def test_link_movie_file_returns_422_when_path_is_outside_show_local_path(
    tmp_path: Path, escape: str
) -> None:
    """Regression (code-scanning py/path-injection): the path must stay under show.local_path.

    The real file exists, so only the containment check can reject it. The
    DB must not be queried beyond loading the show, and the response must
    not echo the offending path.
    """
    from jidou.database import get_session

    library = tmp_path / "movies"
    library.mkdir()
    outside_file = tmp_path / "secret.mkv"
    outside_file.write_text("data")
    raw_path = str(outside_file) if escape == "outside_dir" else str(library / ".." / "secret.mkv")

    show = _make_show(id=1, media_type="movie", local_path=str(library))
    show.content_type = "movie"
    executed: list[object] = []

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show

        async def _execute(stmt: object) -> MagicMock:
            executed.append(stmt)
            return show_result

        session.execute = _execute
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/link-movie-file",
            json={"path": raw_path},
        )
        assert response.status_code == 422
        detail = response.json()["detail"]
        assert "inside the show's local path" in detail
        assert "secret.mkv" not in detail
        assert len(executed) == 1  # only the show lookup; no link/replace side effects
    finally:
        app.dependency_overrides.clear()


def test_link_movie_file_creates_synthetic_file(tmp_path: Path) -> None:
    """On success, creates a synthetic DownloadedFile with episode_id=None."""
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie", local_path=str(tmp_path))
    show.content_type = "movie"
    real_file = tmp_path / "Movie.2020.mkv"
    real_file.write_text("data")
    raw_path = str(real_file)

    linked = _make_linked_file(show_id=1, episode_id=None, raw_path=raw_path)

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.scalars.return_value.all.return_value = []
        local_path_matches_result = MagicMock()
        local_path_matches_result.scalars.return_value.all.return_value = []
        dedup_result = MagicMock()
        dedup_result.scalar_one_or_none.return_value = None
        refetch_result = MagicMock()
        refetch_result.scalar_one.return_value = linked
        session.execute = AsyncMock(
            side_effect=[
                show_result,
                existing_result,
                local_path_matches_result,
                dedup_result,
                refetch_result,
            ]
        )
        nested_ctx = AsyncMock()
        nested_ctx.__aenter__.return_value = None
        nested_ctx.__aexit__.return_value = False
        session.begin_nested = MagicMock(return_value=nested_ctx)
        session.add = MagicMock()
        session.commit = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/link-movie-file",
            json={"path": raw_path},
        )
        assert response.status_code == 200
        assert response.json()["id"] == linked.id
        assert response.json()["episode_id"] is None
    finally:
        app.dependency_overrides.clear()


def test_link_movie_file_relinks_a_previously_orphaned_synthetic_row(tmp_path: Path) -> None:
    """Re-linking a path this show was earlier unlinked from must actually re-link it.

    Regression test (Bugbot finding on PR #524): create_synthetic_import_file
    is keyed on remote_path alone, so re-running it against a path that
    already has a DownloadedFile row (orphaned by a prior `replace`, show_id
    cleared) would silently return that row unchanged -- a 200 response
    while the movie stayed unlinked, and the row permanently un-relinkable
    afterward (a null show_id sorts as "linked to some other show" for
    scan-local-movie-file).
    """
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie", local_path=str(tmp_path))
    show.content_type = "movie"
    real_file = tmp_path / "Movie.2020.mkv"
    real_file.write_text("data")
    raw_path = str(real_file)

    # Orphaned: a DownloadedFile row already exists for this exact path, but
    # its show_id was cleared by an earlier replace.
    orphan = _make_linked_file(show_id=1, episode_id=5, raw_path=raw_path)
    orphan.show_id = None
    orphan.episode_id = None
    orphan.matched_by = None

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.scalars.return_value.all.return_value = []
        local_path_matches_result = MagicMock()
        local_path_matches_result.scalars.return_value.all.return_value = [orphan]
        refetch_result = MagicMock()
        refetch_result.scalar_one.return_value = orphan
        session.execute = AsyncMock(
            side_effect=[show_result, existing_result, local_path_matches_result, refetch_result]
        )
        session.commit = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/link-movie-file",
            json={"path": raw_path},
        )
        assert response.status_code == 200
        assert orphan.show_id == 1
        assert orphan.episode_id is None
        assert orphan.matched_by is None
    finally:
        app.dependency_overrides.clear()


def test_link_movie_file_rejects_a_path_already_linked_to_a_different_show(
    tmp_path: Path,
) -> None:
    """A path already tracked by a different show's synthetic file is not silently stolen."""
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie", local_path=str(tmp_path))
    show.content_type = "movie"
    real_file = tmp_path / "Movie.2020.mkv"
    real_file.write_text("data")
    raw_path = str(real_file)

    other_movie_file = _make_linked_file(show_id=2, episode_id=None, raw_path=raw_path)

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.scalars.return_value.all.return_value = []
        local_path_matches_result = MagicMock()
        local_path_matches_result.scalars.return_value.all.return_value = [other_movie_file]
        session.execute = AsyncMock(
            side_effect=[show_result, existing_result, local_path_matches_result]
        )
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/link-movie-file",
            json={"path": raw_path},
        )
        assert response.status_code == 422
        assert "already linked to a different show" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_link_movie_file_rejects_a_path_already_linked_via_the_normal_pipeline(
    tmp_path: Path,
) -> None:
    """A path tracked by another show's non-synthetic (SFTP-origin) row is rejected too.

    Regression test (Bugbot finding on PR #524): the conflict check
    originally only looked up DownloadedFile by the synthetic-import://
    remote_path, so a file already routed to another show through the
    normal SFTP scan/download/match/route pipeline (a real remote_path,
    not synthetic) was invisible to it -- a manual path entry would then
    create a second DownloadedFile row for the same on-disk file, letting
    two shows claim it simultaneously.
    """
    from jidou.database import get_session

    show = _make_show(id=1, media_type="movie", local_path=str(tmp_path))
    show.content_type = "movie"
    real_file = tmp_path / "Movie.2020.mkv"
    real_file.write_text("data")
    raw_path = str(real_file)

    other_show_pipeline_file = _make_linked_file(show_id=2, episode_id=None, raw_path=raw_path)
    other_show_pipeline_file.remote_path = "sftp://remote-host/incoming/Movie.2020.mkv"

    async def _session() -> AsyncMock:
        session = AsyncMock()
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        existing_result = MagicMock()
        existing_result.scalars.return_value.all.return_value = []
        local_path_matches_result = MagicMock()
        local_path_matches_result.scalars.return_value.all.return_value = [other_show_pipeline_file]
        session.execute = AsyncMock(
            side_effect=[show_result, existing_result, local_path_matches_result]
        )
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).post(
            "/api/shows/1/link-movie-file",
            json={"path": raw_path},
        )
        assert response.status_code == 422
        assert "already linked to a different show" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# POST /api/shows/{show_id}/refresh-metadata
# ---------------------------------------------------------------------------

_REFRESH = "jidou.orchestrators.show_metadata_refresh_orchestrator.ShowMetadataRefreshOrchestrator"


def _refresh_client(show: MagicMock | None):
    """Override the DB session and TMDB service; return a TestClient."""
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    session = AsyncMock()
    session.refresh = AsyncMock()
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_tmdb] = _make_tmdb_mock
    return TestClient(app), session


def test_refresh_metadata_returns_the_updated_show() -> None:
    show = _make_show(id=1)
    client, session = _refresh_client(show)
    try:
        with (
            patch("jidou.api.routes.shows.get_show_or_404", AsyncMock(return_value=show)),
            patch(f"{_REFRESH}.refresh_show", new=AsyncMock()) as refresh,
        ):
            response = client.post("/api/shows/1/refresh-metadata")
        assert response.status_code == 200
        assert response.json()["id"] == 1
        refresh.assert_awaited_once_with(show)
        session.refresh.assert_awaited_once_with(show)
    finally:
        app.dependency_overrides.clear()


def test_refresh_metadata_unknown_show_is_404() -> None:
    from fastapi import HTTPException

    client, _ = _refresh_client(None)
    try:
        with patch(
            "jidou.api.routes.shows.get_show_or_404",
            AsyncMock(side_effect=HTTPException(status_code=404, detail="Show not found")),
        ):
            response = client.post("/api/shows/999/refresh-metadata")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_refresh_metadata_tmdb_failure_is_502() -> None:
    show = _make_show(id=1)
    client, _ = _refresh_client(show)
    try:
        with (
            patch("jidou.api.routes.shows.get_show_or_404", AsyncMock(return_value=show)),
            patch(f"{_REFRESH}.refresh_show", new=AsyncMock(side_effect=RuntimeError("TMDB down"))),
        ):
            response = client.post("/api/shows/1/refresh-metadata")
        assert response.status_code == 502
    finally:
        app.dependency_overrides.clear()


def test_refresh_metadata_works_for_a_movie() -> None:
    movie = _make_show(id=2, media_type="movie")
    client, _ = _refresh_client(movie)
    try:
        with (
            patch("jidou.api.routes.shows.get_show_or_404", AsyncMock(return_value=movie)),
            patch(f"{_REFRESH}.refresh_show", new=AsyncMock()),
        ):
            response = client.post("/api/shows/2/refresh-metadata")
        assert response.status_code == 200
        assert response.json()["media_type"] == "movie"
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# PUT /api/shows/{show_id}/specials
# ---------------------------------------------------------------------------


def _put_specials(show: MagicMock | None, enabled: bool) -> tuple[Any, MagicMock]:
    """PUT the specials toggle with the show lookup and the TMDB orchestrator mocked.

    Returns:
        The response and the patched ``TMDBOrchestrator`` class mock.
    """
    from jidou.api.dependencies import get_tmdb
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=show)
    app.dependency_overrides[get_tmdb] = _make_tmdb_mock
    try:
        with patch("jidou.orchestrators.tmdb_orchestrator.TMDBOrchestrator") as mock_orch:
            mock_orch.return_value.sync_show_episodes = AsyncMock()
            response = TestClient(app).put("/api/shows/1/specials", json={"enabled": enabled})
        return response, mock_orch
    finally:
        app.dependency_overrides.clear()


def test_enable_specials_sets_flag_and_syncs_live() -> None:
    """Enabling sets sync_specials and immediately syncs, bypassing the TMDB cache."""
    show = _make_show(id=1)
    show.sync_specials = False

    response, mock_orch = _put_specials(show, True)

    assert response.status_code == 200
    assert response.json()["sync_specials"] is True
    assert show.sync_specials is True
    mock_orch.return_value.sync_show_episodes.assert_awaited_once_with(show, bypass_cache=True)


def test_disable_specials_clears_flag_without_syncing() -> None:
    """Disabling only clears the flag: no TMDB sync, no episode deletion."""
    show = _make_show(id=1)
    show.sync_specials = True

    response, mock_orch = _put_specials(show, False)

    assert response.status_code == 200
    assert response.json()["sync_specials"] is False
    mock_orch.return_value.sync_show_episodes.assert_not_awaited()


def test_specials_toggle_rejects_a_movie() -> None:
    """Movies have no seasons, so the toggle is a 422 and the flag is untouched."""
    show = _make_show(id=1)
    show.media_type = "movie"
    show.sync_specials = False

    response, mock_orch = _put_specials(show, True)

    assert response.status_code == 422
    assert show.sync_specials is False
    mock_orch.return_value.sync_show_episodes.assert_not_awaited()


def test_specials_toggle_returns_404_when_show_not_found() -> None:
    """An unknown show is a 404."""
    response, _ = _put_specials(None, True)

    assert response.status_code == 404


def test_enable_specials_on_show_with_active_episode_group_still_succeeds() -> None:
    """The flag is stored even though an active group keeps specials out of the sync."""
    show = _make_show(id=1)
    show.sync_specials = False
    show.active_episode_group_id = "group-1"

    response, _ = _put_specials(show, True)

    assert response.status_code == 200
    assert show.sync_specials is True
