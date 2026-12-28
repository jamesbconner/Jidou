"""Tests for the /files API routes."""

from collections.abc import AsyncIterator, Callable
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from jidou.main import app
from jidou.models.downloaded_file import DownloadedFile, FileStatus, MatchedBy

# Folders here are temporary or made up; confinement has its own tests.
pytestmark = pytest.mark.usefixtures("any_media_folder")


def _no_duplicate() -> MagicMock:
    """Result of the lookup for another file already on the episode: none."""
    result = MagicMock()
    result.scalars.return_value.first.return_value = None
    return result


def _make_file(
    *,
    id: int = 1,
    status: str = FileStatus.DISCOVERED,
    show_id: int | None = None,
) -> MagicMock:
    """Build a minimal DownloadedFile mock."""
    from datetime import UTC, datetime

    f = MagicMock(spec=DownloadedFile)
    f.id = id
    f.show_id = show_id
    f.episode_id = None
    f.original_filename = "show.s01e01.mkv"
    f.remote_path = "/shows/show.s01e01.mkv"
    f.local_path = None
    f.file_size = 1_000_000
    f.hash_sha256 = None
    f.status = status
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


def _session_override(
    single: MagicMock | None = None,
    many: list[MagicMock] | None = None,
    scalar_count: int | None = None,
) -> type[AsyncMock]:
    async def _mock_session() -> AsyncMock:
        session = AsyncMock()
        result = MagicMock()
        result.scalar_one_or_none.return_value = single
        result.scalar_one.return_value = single
        result.scalars.return_value.all.return_value = many or ([single] if single else [])
        session.execute = AsyncMock(return_value=result)
        session.flush = AsyncMock()
        session.refresh = AsyncMock()
        # list_files issues a scalar count query for X-Total-Count header.
        items = many or ([single] if single else [])
        _count = scalar_count if scalar_count is not None else len(items)
        session.scalar = AsyncMock(return_value=_count)
        yield session

    return _mock_session  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# GET /api/files
# ---------------------------------------------------------------------------


def test_list_files_returns_200() -> None:
    """GET /api/files returns a list of files."""
    from jidou.database import get_session

    f = _make_file()
    app.dependency_overrides[get_session] = _session_override(many=[f])
    try:
        response = TestClient(app).get("/api/files")
        assert response.status_code == 200
        assert isinstance(response.json(), list)
    finally:
        app.dependency_overrides.clear()


def test_list_files_with_valid_status_filter() -> None:
    """GET /api/files?status=pending returns 200."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(many=[])
    try:
        response = TestClient(app).get("/api/files?status=pending")
        assert response.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_list_files_with_invalid_status_returns_400() -> None:
    """GET /api/files?status=<bad> returns 400."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(many=[])
    try:
        response = TestClient(app).get("/api/files?status=nonexistent")
        assert response.status_code == 400
        assert "Invalid status" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_list_files_returns_x_total_count_header() -> None:
    """GET /api/files includes X-Total-Count header reflecting total matches."""
    from jidou.database import get_session

    files = [_make_file(id=i) for i in range(1, 4)]
    app.dependency_overrides[get_session] = _session_override(many=files, scalar_count=3)
    try:
        response = TestClient(app).get("/api/files")
        assert response.status_code == 200
        assert response.headers.get("x-total-count") == "3"
    finally:
        app.dependency_overrides.clear()


def test_list_files_search_param_returns_200() -> None:
    """GET /api/files?search=<term> is accepted and returns 200."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(many=[], scalar_count=0)
    try:
        response = TestClient(app).get("/api/files?search=show.s01e01")
        assert response.status_code == 200
        assert isinstance(response.json(), list)
        assert response.headers.get("x-total-count") == "0"
    finally:
        app.dependency_overrides.clear()


def test_list_files_search_and_status_combined() -> None:
    """GET /api/files?search=<term>&status=<status> returns 200."""
    from jidou.database import get_session

    f = _make_file(status="error")
    app.dependency_overrides[get_session] = _session_override(many=[f], scalar_count=1)
    try:
        response = TestClient(app).get("/api/files?search=show&status=error")
        assert response.status_code == 200
        assert response.headers.get("x-total-count") == "1"
    finally:
        app.dependency_overrides.clear()


def test_list_files_excludes_ignored_by_default() -> None:
    """GET /api/files with no status filter excludes ignored files by default."""
    from jidou.database import get_session

    sessions: list[AsyncMock] = []

    async def _session() -> AsyncMock:
        session = AsyncMock()
        result = MagicMock()
        result.scalars.return_value.all.return_value = []
        session.execute = AsyncMock(return_value=result)
        session.scalar = AsyncMock(return_value=0)
        sessions.append(session)
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).get("/api/files")
        assert response.status_code == 200
        stmt = sessions[0].execute.await_args_list[0].args[0]
        compiled = str(stmt.compile(compile_kwargs={"literal_binds": True}))
        where_clause = compiled.lower().split("where", 1)[1]
        assert "!=" in where_clause
        assert "ignored" in where_clause
    finally:
        app.dependency_overrides.clear()


def test_list_files_show_ignored_true_includes_ignored() -> None:
    """GET /api/files?show_ignored=true omits the ignored-exclusion filter."""
    from jidou.database import get_session

    sessions: list[AsyncMock] = []

    async def _session() -> AsyncMock:
        session = AsyncMock()
        result = MagicMock()
        result.scalars.return_value.all.return_value = []
        session.execute = AsyncMock(return_value=result)
        session.scalar = AsyncMock(return_value=0)
        sessions.append(session)
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).get("/api/files?show_ignored=true")
        assert response.status_code == 200
        stmt = sessions[0].execute.await_args_list[0].args[0]
        compiled = str(stmt.compile(compile_kwargs={"literal_binds": True}))
        assert "where" not in compiled.lower()
    finally:
        app.dependency_overrides.clear()


def test_list_files_explicit_status_ignores_show_ignored_flag() -> None:
    """An explicit status filter is unaffected by show_ignored (default false)."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(many=[], scalar_count=0)
    try:
        response = TestClient(app).get("/api/files?status=matched")
        assert response.status_code == 200
    finally:
        app.dependency_overrides.clear()


def _captured_list_sql(query: str) -> tuple[str, str, list[dict[str, object]]]:
    """GET /api/files?<query> and return the count SQL, the page SQL and the body.

    Args:
        query: The query string (without ``?``).

    Returns:
        ``(count_sql, page_sql, json_body)`` with literal binds compiled in.
    """
    from jidou.database import get_session

    sessions: list[AsyncMock] = []
    row = _make_file(id=2, status=FileStatus.MATCHED)
    row.duplicate_of_file_id = 1

    async def _session() -> AsyncMock:
        session = AsyncMock()
        result = MagicMock()
        result.scalars.return_value.all.return_value = [row]
        session.execute = AsyncMock(return_value=result)
        session.scalar = AsyncMock(return_value=1)
        sessions.append(session)
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        response = TestClient(app).get(f"/api/files?{query}")
        assert response.status_code == 200
        count_stmt = sessions[0].scalar.await_args_list[0].args[0]
        page_stmt = sessions[0].execute.await_args_list[0].args[0]
        return (
            str(count_stmt.compile(compile_kwargs={"literal_binds": True})),
            str(page_stmt.compile(compile_kwargs={"literal_binds": True})),
            response.json(),
        )
    finally:
        app.dependency_overrides.clear()


def test_list_files_duplicates_only_filters_flagged_files() -> None:
    """GET /api/files?duplicates_only=true keeps only flagged duplicates (D33)."""
    count_sql, page_sql, body = _captured_list_sql("duplicates_only=true")
    assert "downloaded_files.duplicate_of_file_id IS NOT NULL" in count_sql
    assert "downloaded_files.duplicate_of_file_id IS NOT NULL" in page_sql
    assert body[0]["duplicate_of_file_id"] == 1


def test_list_files_without_duplicates_only_does_not_filter_duplicates() -> None:
    """The duplicate filter is off by default."""
    count_sql, page_sql, _ = _captured_list_sql("")
    assert "duplicate_of_file_id IS NOT NULL" not in count_sql
    assert "duplicate_of_file_id IS NOT NULL" not in page_sql


# ---------------------------------------------------------------------------
# GET /api/files/{file_id}
# ---------------------------------------------------------------------------


def test_get_file_returns_200() -> None:
    """GET /api/files/{id} returns the file record."""
    from jidou.database import get_session

    f = _make_file(id=1)
    app.dependency_overrides[get_session] = _session_override(single=f)
    try:
        response = TestClient(app).get("/api/files/1")
        assert response.status_code == 200
        assert response.json()["id"] == 1
    finally:
        app.dependency_overrides.clear()


def test_get_file_returns_404_when_not_found() -> None:
    """GET /api/files/{id} returns 404 for an unknown ID."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).get("/api/files/9999")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# POST /api/files/{file_id}/match
#
# Business-logic scenarios (show resolution, TMDB creation, episode tracking,
# etc.) now live in tests/test_orchestrators/test_manual_match_orchestrator.py
# alongside ManualMatchOrchestrator itself. This file keeps only the checks
# that stay in the route layer (404 file lookup, 422 mutual exclusion, 409
# status guard) plus one thin end-to-end test proving the route wires
# through to the orchestrator correctly.
# ---------------------------------------------------------------------------


def test_match_file_returns_404_when_file_missing() -> None:
    """POST /api/files/{id}/match returns 404 when the file doesn't exist."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).post("/api/files/9999/match", json={"show_id": 5})
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_match_file_both_show_id_and_tmdb_id_returns_422() -> None:
    """POST /api/files/{id}/match with both show_id and tmdb_id returns 422."""
    from jidou.database import get_session

    f = _make_file(id=1, status=FileStatus.UNMATCHED)
    app.dependency_overrides[get_session] = _session_override(single=f)
    try:
        response = TestClient(app).post("/api/files/1/match", json={"show_id": 1, "tmdb_id": 99})
        assert response.status_code == 422
        assert "both" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_match_file_downloading_returns_409() -> None:
    """POST /api/files/{id}/match on a DOWNLOADING file must return 409."""
    from jidou.database import get_session

    f = _make_file(id=1, status=FileStatus.DOWNLOADING)

    async def _single_query_session() -> AsyncMock:
        session = AsyncMock()
        file_result = MagicMock()
        file_result.scalar_one_or_none.return_value = f
        session.execute = AsyncMock(return_value=file_result)
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _single_query_session
    try:
        response = TestClient(app).post("/api/files/1/match", json={"show_id": 5})
        assert response.status_code == 409
    finally:
        app.dependency_overrides.clear()


def test_match_file_happy_path_calls_through_to_orchestrator() -> None:
    """A valid show_id request reaches ManualMatchOrchestrator and returns its result.

    Thin end-to-end proof that the route's validation-then-delegate wiring
    works; the actual matching behavior is covered exhaustively in
    test_manual_match_orchestrator.py.
    """
    from jidou.database import get_session
    from jidou.models.downloaded_file import MatchedBy
    from jidou.models.show import Show

    f = _make_file(id=1, status=FileStatus.UNMATCHED)
    f.parsed_season = None  # triggers heuristic extraction + episode lookup
    f.parsed_episode = None
    show = MagicMock(spec=Show)
    show.id = 5
    show.title = "Test Show"
    show.local_path = "/media/test"

    async def _three_query_session() -> AsyncMock:
        session = AsyncMock()
        file_result = MagicMock()
        file_result.scalar_one_or_none.return_value = f
        show_result = MagicMock()
        show_result.scalar_one_or_none.return_value = show
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = MagicMock(id=7, season_number=1)
        orphan_result = MagicMock()
        reload_result = MagicMock()  # route re-selects the file with show/episode loaded
        reload_result.scalar_one.return_value = f
        session.execute = AsyncMock(
            side_effect=[
                file_result,
                show_result,
                ep_result,
                _no_duplicate(),
                orphan_result,
                reload_result,
            ]
        )
        session.flush = AsyncMock()
        session.commit = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _three_query_session
    try:
        response = TestClient(app).post("/api/files/1/match", json={"show_id": 5})
        assert response.status_code == 200
        assert f.status == FileStatus.MATCHED
        assert f.show_id == show.id
        assert f.matched_by == MatchedBy.MANUAL
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# PATCH /api/files/{file_id}
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# POST /api/files/{id}/ignore
# ---------------------------------------------------------------------------


def test_ignore_file_from_unmatched() -> None:
    """POST /api/files/{id}/ignore transitions an UNMATCHED file to IGNORED."""
    from jidou.database import get_session

    f = _make_file(id=1, status=FileStatus.UNMATCHED)
    app.dependency_overrides[get_session] = _session_override(single=f)
    try:
        response = TestClient(app).post("/api/files/1/ignore")
        assert response.status_code == 200
        assert f.status == FileStatus.IGNORED
        assert f.ignored_reason == "manual"
    finally:
        app.dependency_overrides.clear()


def test_ignore_file_from_error() -> None:
    """POST /api/files/{id}/ignore transitions an ERROR file to IGNORED."""
    from jidou.database import get_session

    f = _make_file(id=1, status=FileStatus.ERROR)
    f.error_message = "permanent failure"
    app.dependency_overrides[get_session] = _session_override(single=f)
    try:
        response = TestClient(app).post("/api/files/1/ignore")
        assert response.status_code == 200
        assert f.status == FileStatus.IGNORED
        assert f.error_message is None
    finally:
        app.dependency_overrides.clear()


def test_ignore_file_not_found_returns_404() -> None:
    """POST /api/files/{id}/ignore returns 404 for an unknown file ID."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).post("/api/files/9999/ignore")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_ignore_file_non_ignorable_status_returns_409() -> None:
    """POST /api/files/{id}/ignore rejects files in a status that can't be ignored."""
    from jidou.database import get_session

    f = _make_file(id=1, status=FileStatus.MATCHED)
    app.dependency_overrides[get_session] = _session_override(single=f)
    try:
        response = TestClient(app).post("/api/files/1/ignore")
        assert response.status_code == 409
    finally:
        app.dependency_overrides.clear()


def test_patch_file_show_id() -> None:
    """PATCH /api/files/{id} with show_id updates the show assignment."""
    from jidou.database import get_session

    f = _make_file(id=1, show_id=None)
    app.dependency_overrides[get_session] = _session_override(single=f)
    try:
        response = TestClient(app).patch("/api/files/1", json={"show_id": 42})
        assert response.status_code == 200
        assert f.show_id == 42
    finally:
        app.dependency_overrides.clear()


def test_patch_file_status() -> None:
    """PATCH /api/files/{id} with status updates the file status."""
    from jidou.database import get_session

    f = _make_file(id=1, status=FileStatus.ERROR)
    app.dependency_overrides[get_session] = _session_override(single=f)
    try:
        response = TestClient(app).patch("/api/files/1", json={"status": "downloaded"})
        assert response.status_code == 200
        assert f.status == FileStatus.DOWNLOADED
    finally:
        app.dependency_overrides.clear()


def test_patch_file_invalid_status_returns_422() -> None:
    """PATCH /api/files/{id} with a bad status string returns 422 (Pydantic pattern validation)."""
    from jidou.database import get_session

    f = _make_file(id=1)
    app.dependency_overrides[get_session] = _session_override(single=f)
    try:
        response = TestClient(app).patch("/api/files/1", json={"status": "not_a_status"})
        # Pydantic's pattern constraint on FilePatch.status rejects bad values
        # before the route handler runs, returning 422 Unprocessable Entity.
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_patch_file_not_found_returns_404() -> None:
    """PATCH /api/files/{id} returns 404 for an unknown file ID."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).patch("/api/files/9999", json={"status": "pending"})
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_patch_file_partial_only_updates_provided_fields() -> None:
    """PATCH /api/files/{id} with only status leaves show_id unchanged."""
    from jidou.database import get_session

    f = _make_file(id=1, status=FileStatus.ERROR, show_id=7)
    original_show_id = f.show_id
    app.dependency_overrides[get_session] = _session_override(single=f)
    try:
        response = TestClient(app).patch("/api/files/1", json={"status": "pending"})
        assert response.status_code == 200
        assert f.show_id == original_show_id
        assert f.status == FileStatus.PENDING
    finally:
        app.dependency_overrides.clear()


def test_patch_file_show_id_change_clears_stale_episode() -> None:
    """PATCH show_id to a different value clears episode_id and matched_by."""
    from jidou.database import get_session

    f = _make_file(id=1, show_id=5)
    f.episode_id = 99
    f.matched_by = "llm"

    app.dependency_overrides[get_session] = _session_override(single=f)
    try:
        response = TestClient(app).patch("/api/files/1", json={"show_id": 10})
        assert response.status_code == 200
        assert f.show_id == 10
        assert f.episode_id is None
        assert f.matched_by == MatchedBy.MANUAL
    finally:
        app.dependency_overrides.clear()


def test_patch_file_show_id_same_value_preserves_episode() -> None:
    """PATCH show_id with the same value does not clear episode_id."""
    from jidou.database import get_session

    f = _make_file(id=1, show_id=5)
    f.episode_id = 99
    f.matched_by = "heuristic"

    app.dependency_overrides[get_session] = _session_override(single=f)
    try:
        response = TestClient(app).patch("/api/files/1", json={"show_id": 5})
        assert response.status_code == 200
        assert f.episode_id == 99
        assert f.matched_by == "heuristic"
    finally:
        app.dependency_overrides.clear()


def test_patch_file_explicit_episode_wins_over_show_clear() -> None:
    """PATCH show_id with explicit episode_id keeps the caller-provided episode."""
    from jidou.database import get_session
    from jidou.models.episode import Episode

    f = _make_file(id=1, show_id=5)
    f.episode_id = 99  # old episode
    f.matched_by = "llm"

    ep = MagicMock(spec=Episode)
    ep.id = 42
    ep.show_id = 10
    ep.file_tracked = False

    async def _explicit_ep_session() -> AsyncMock:
        session = AsyncMock()
        file_result = MagicMock()
        file_result.scalar_one_or_none.return_value = f
        show_orphan_delete_result = MagicMock()  # show_changed → purge old-show orphans
        ep_orphan_delete_result = MagicMock()  # episode_id set → purge file orphans
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        # count for old ep (99→42 change); return 1 so old-ep clearing is skipped
        count_result = MagicMock()
        count_result.scalar.return_value = 1
        requery_result = MagicMock()
        requery_result.scalar_one.return_value = f
        session.execute = AsyncMock(
            side_effect=[
                file_result,
                show_orphan_delete_result,
                ep_orphan_delete_result,
                ep_result,
                _no_duplicate(),
                count_result,
                requery_result,
            ]
        )
        session.flush = AsyncMock()
        session.refresh = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _explicit_ep_session
    try:
        response = TestClient(app).patch("/api/files/1", json={"show_id": 10, "episode_id": 42})
        assert response.status_code == 200
        assert f.show_id == 10
        assert f.episode_id == 42
        assert f.matched_by == MatchedBy.MANUAL  # a hand edit; not in FilePatch schema
    finally:
        app.dependency_overrides.clear()


def test_patch_file_show_id_conflict_returns_409() -> None:
    """PATCH /api/files/{id} returns 409 when the new show_id violates the unique constraint."""
    from sqlalchemy.exc import IntegrityError

    from jidou.database import get_session

    f = _make_file(id=1, show_id=None)

    orig = Exception("unique constraint violated")
    orig.pgcode = "23505"  # type: ignore[attr-defined]

    async def _conflict_session() -> AsyncMock:
        session = AsyncMock()
        result = MagicMock()
        result.scalar_one_or_none.return_value = f
        session.execute = AsyncMock(return_value=result)
        session.flush = AsyncMock(side_effect=IntegrityError("stmt", {}, orig))
        session.rollback = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _conflict_session
    try:
        response = TestClient(app).patch("/api/files/1", json={"show_id": 42})
        assert response.status_code == 409
        assert "already exists" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_patch_file_fk_violation_returns_422() -> None:
    """PATCH /api/files/{id} returns 422 when episode_id references a non-existent row."""
    from sqlalchemy.exc import IntegrityError

    from jidou.database import get_session
    from jidou.models.episode import Episode

    f = _make_file(id=1, show_id=5)

    ep = MagicMock(spec=Episode)
    ep.id = 9999
    ep.show_id = 5
    ep.file_tracked = False

    orig = Exception("foreign key constraint violated")
    orig.pgcode = "23503"  # type: ignore[attr-defined]

    async def _fk_session() -> AsyncMock:
        session = AsyncMock()
        file_result = MagicMock()
        file_result.scalar_one_or_none.return_value = f
        delete_result = MagicMock()
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        session.execute = AsyncMock(
            side_effect=[file_result, delete_result, ep_result, _no_duplicate()]
        )
        session.flush = AsyncMock(side_effect=IntegrityError("stmt", {}, orig))
        session.rollback = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _fk_session
    try:
        response = TestClient(app).patch("/api/files/1", json={"episode_id": 9999})
        assert response.status_code == 422
        assert "does not exist" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_patch_file_episode_id_marks_target_episode_tracked() -> None:
    """PATCH /api/files/{id} with episode_id updates the target Episode's tracking fields."""
    from jidou.database import get_session
    from jidou.models.episode import Episode

    f = _make_file(id=1, show_id=5)
    f.local_path = "/media/show.s01e01.mkv"

    ep = MagicMock(spec=Episode)
    ep.id = 42
    ep.show_id = 5  # matches file.show_id
    ep.file_tracked = False
    ep.tracked_filename = None
    ep.tracked_source = None
    ep.file_tracked_at = None

    async def _episode_patch_session() -> AsyncMock:
        session = AsyncMock()
        file_result = MagicMock()
        file_result.scalar_one_or_none.return_value = f
        delete_result = MagicMock()
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        requery_result = MagicMock()
        requery_result.scalar_one.return_value = f
        session.execute = AsyncMock(
            side_effect=[file_result, delete_result, ep_result, _no_duplicate(), requery_result]
        )
        session.flush = AsyncMock()
        session.refresh = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _episode_patch_session
    try:
        response = TestClient(app).patch("/api/files/1", json={"episode_id": 42})
        assert response.status_code == 200
        assert f.episode_id == 42
        assert ep.file_tracked is True
        assert ep.tracked_source == "match"
        assert ep.tracked_filename == "/media/show.s01e01.mkv"
        assert ep.file_tracked_at is not None
    finally:
        app.dependency_overrides.clear()


def test_patch_file_reassign_episode_clears_stale_tracking() -> None:
    """PATCH episode_id clears file_tracked on the old episode when no other file shares it."""
    from jidou.database import get_session
    from jidou.models.episode import Episode

    f = _make_file(id=1, show_id=5)
    f.local_path = "/media/show.s01e01.mkv"
    f.episode_id = 10  # old episode

    new_ep = MagicMock(spec=Episode)
    new_ep.id = 42
    new_ep.show_id = 5  # same show as the file
    new_ep.file_tracked = False

    old_ep = MagicMock(spec=Episode)
    old_ep.id = 10
    old_ep.file_tracked = True
    old_ep.tracked_filename = "/media/show.s01e01.mkv"
    old_ep.tracked_source = "match"
    old_ep.file_tracked_at = "2026-01-01"

    async def _reassign_session() -> AsyncMock:
        session = AsyncMock()
        file_result = MagicMock()
        file_result.scalar_one_or_none.return_value = f
        delete_result = MagicMock()
        new_ep_result = MagicMock()
        new_ep_result.scalar_one_or_none.return_value = new_ep
        count_result = MagicMock()
        count_result.scalar.return_value = 0  # no other file points to old episode
        old_ep_result = MagicMock()
        old_ep_result.scalar_one_or_none.return_value = old_ep
        requery_result = MagicMock()
        requery_result.scalar_one.return_value = f
        session.execute = AsyncMock(
            side_effect=[
                file_result,
                delete_result,
                new_ep_result,
                _no_duplicate(),
                count_result,
                old_ep_result,
                requery_result,
            ]
        )
        session.flush = AsyncMock()
        session.refresh = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _reassign_session
    try:
        response = TestClient(app).patch("/api/files/1", json={"episode_id": 42})
        assert response.status_code == 200
        assert f.episode_id == 42
        assert new_ep.file_tracked is True
        assert new_ep.tracked_source == "match"
        assert old_ep.file_tracked is False
        assert old_ep.tracked_filename is None
        assert old_ep.tracked_source is None
        assert old_ep.file_tracked_at is None
    finally:
        app.dependency_overrides.clear()


def test_patch_file_reassign_skips_clear_when_other_file_shares_episode() -> None:
    """PATCH episode_id does not clear old episode tracking when another file still points to it."""
    from jidou.database import get_session
    from jidou.models.episode import Episode

    f = _make_file(id=1, show_id=5)
    f.local_path = "/media/show.s01e01.mkv"
    f.episode_id = 10  # old episode

    new_ep = MagicMock(spec=Episode)
    new_ep.id = 42
    new_ep.show_id = 5
    new_ep.file_tracked = False

    old_ep = MagicMock(spec=Episode)
    old_ep.id = 10
    old_ep.file_tracked = True  # should remain True

    async def _shared_episode_session() -> AsyncMock:
        session = AsyncMock()
        file_result = MagicMock()
        file_result.scalar_one_or_none.return_value = f
        delete_result = MagicMock()
        new_ep_result = MagicMock()
        new_ep_result.scalar_one_or_none.return_value = new_ep
        count_result = MagicMock()
        count_result.scalar.return_value = 1  # another file still references old episode
        requery_result = MagicMock()
        requery_result.scalar_one.return_value = f
        session.execute = AsyncMock(
            side_effect=[
                file_result,
                delete_result,
                new_ep_result,
                _no_duplicate(),
                count_result,
                requery_result,
            ]
        )
        session.flush = AsyncMock()
        session.refresh = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _shared_episode_session
    try:
        response = TestClient(app).patch("/api/files/1", json={"episode_id": 42})
        assert response.status_code == 200
        assert old_ep.file_tracked is True  # not cleared — another file still points there
    finally:
        app.dependency_overrides.clear()


def test_patch_file_episode_id_null_clears_parsed_season_episode() -> None:
    """PATCH episode_id=null clears parsed_season and parsed_episode to avoid stale routing."""
    from jidou.database import get_session

    f = _make_file(id=1, show_id=5)
    f.episode_id = 42
    f.parsed_season = 2
    f.parsed_episode = 5

    requery_result = MagicMock()
    requery_result.scalar_one.return_value = f

    async def _null_episode_session() -> AsyncMock:
        session = AsyncMock()
        file_result = MagicMock()
        file_result.scalar_one_or_none.return_value = f
        count_result = MagicMock()
        count_result.scalar.return_value = 0  # no other file shares old episode
        old_ep_result = MagicMock()
        old_ep_result.scalar_one_or_none.return_value = None
        requery = MagicMock()
        requery.scalar_one.return_value = f
        session.execute = AsyncMock(side_effect=[file_result, count_result, old_ep_result, requery])
        session.flush = AsyncMock()
        session.refresh = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _null_episode_session
    try:
        response = TestClient(app).patch("/api/files/1", json={"episode_id": None})
        assert response.status_code == 200
        assert f.episode_id is None
        assert f.parsed_season is None
        assert f.parsed_episode is None
    finally:
        app.dependency_overrides.clear()


def test_patch_file_episode_id_returns_422_for_wrong_show() -> None:
    """PATCH episode_id returns 422 when the episode belongs to a different show."""
    from jidou.database import get_session
    from jidou.models.episode import Episode

    f = _make_file(id=1, show_id=5)
    f.episode_id = None

    ep = MagicMock(spec=Episode)
    ep.id = 42
    ep.show_id = 99  # wrong show

    async def _wrong_show_session() -> AsyncMock:
        session = AsyncMock()
        file_result = MagicMock()
        file_result.scalar_one_or_none.return_value = f
        delete_result = MagicMock()
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        session.execute = AsyncMock(side_effect=[file_result, delete_result, ep_result])
        session.flush = AsyncMock()
        session.refresh = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _wrong_show_session
    try:
        response = TestClient(app).patch("/api/files/1", json={"episode_id": 42})
        assert response.status_code == 422
        assert "does not belong" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_patch_file_episode_id_returns_409_when_already_tracked() -> None:
    """PATCH episode_id returns 409 when the target episode is already tracked by another file."""
    from jidou.database import get_session
    from jidou.models.episode import Episode

    f = _make_file(id=1, show_id=5)
    f.episode_id = None  # file not yet linked — so old_episode_id != new episode_id

    ep = MagicMock(spec=Episode)
    ep.id = 42
    ep.show_id = 5  # correct show
    ep.file_tracked = True  # already tracked by another file

    async def _already_tracked_session() -> AsyncMock:
        session = AsyncMock()
        file_result = MagicMock()
        file_result.scalar_one_or_none.return_value = f
        delete_result = MagicMock()
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        session.execute = AsyncMock(side_effect=[file_result, delete_result, ep_result])
        session.flush = AsyncMock()
        session.refresh = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _already_tracked_session
    try:
        response = TestClient(app).patch("/api/files/1", json={"episode_id": 42})
        assert response.status_code == 409
        assert "already tracked" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_patch_file_episode_id_allows_same_episode_relink() -> None:
    """PATCH episode_id to the same episode the file is already on does not raise 409."""
    from jidou.database import get_session
    from jidou.models.episode import Episode

    f = _make_file(id=1, show_id=5)
    f.episode_id = 42  # already on this episode
    f.local_path = "/media/show.s01e01.mkv"

    ep = MagicMock(spec=Episode)
    ep.id = 42
    ep.show_id = 5
    ep.file_tracked = True  # tracked by THIS file — should not raise 409

    async def _same_episode_session() -> AsyncMock:
        session = AsyncMock()
        file_result = MagicMock()
        file_result.scalar_one_or_none.return_value = f
        delete_result = MagicMock()
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = ep
        requery_result = MagicMock()
        requery_result.scalar_one.return_value = f
        session.execute = AsyncMock(
            side_effect=[file_result, delete_result, ep_result, _no_duplicate(), requery_result]
        )
        session.flush = AsyncMock()
        session.refresh = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _same_episode_session
    try:
        response = TestClient(app).patch("/api/files/1", json={"episode_id": 42})
        assert response.status_code == 200
        assert ep.file_tracked is True  # tracking not disturbed
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# GET /api/files/{file_id}/tmdb-suggestions
# ---------------------------------------------------------------------------


def test_tmdb_suggestions_returns_results() -> None:
    """GET /api/files/{id}/tmdb-suggestions returns TMDB search results."""
    from unittest.mock import patch

    from jidou.database import get_session

    f = _make_file(id=1, status=FileStatus.UNMATCHED)
    f.parsed_show_name = "Breaking Bad"

    app.dependency_overrides[get_session] = _session_override(single=f)
    try:
        with patch(
            "jidou.api.routes.files.TMDBService",
            autospec=True,
        ) as mock_tmdb:
            mock_tmdb.return_value.search = AsyncMock(
                return_value={
                    "results": [
                        {
                            "id": 1396,
                            "name": "Breaking Bad",
                            "media_type": "tv",
                            "overview": "A chemistry teacher turns to crime.",
                            "poster_path": "/poster.jpg",
                            "first_air_date": "2008-01-20",
                            "vote_average": 9.5,
                        },
                        {
                            "id": 999,
                            "title": "Breaking Film",
                            "media_type": "movie",
                            "overview": "Some movie.",
                            "poster_path": None,
                            "release_date": "2020-01-01",
                            "vote_average": 6.0,
                        },
                    ]
                }
            )
            response = TestClient(app).get("/api/files/1/tmdb-suggestions")
        assert response.status_code == 200
        data = response.json()
        assert data["query"] == "Breaking Bad"
        assert len(data["results"]) == 2
        assert data["results"][0]["tmdb_id"] == 1396
        assert data["results"][0]["title"] == "Breaking Bad"
    finally:
        app.dependency_overrides.clear()


def test_tmdb_suggestions_no_parsed_name_returns_422() -> None:
    """GET /api/files/{id}/tmdb-suggestions with no parsed_show_name returns 422."""
    from jidou.database import get_session

    f = _make_file(id=1, status=FileStatus.UNMATCHED)
    f.parsed_show_name = None

    app.dependency_overrides[get_session] = _session_override(single=f)
    try:
        response = TestClient(app).get("/api/files/1/tmdb-suggestions")
        assert response.status_code == 422
        assert "parsed_show_name" in response.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_tmdb_suggestions_file_not_found_returns_404() -> None:
    """GET /api/files/{id}/tmdb-suggestions returns 404 for unknown file."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(single=None)
    try:
        response = TestClient(app).get("/api/files/9999/tmdb-suggestions")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# POST /api/files/verify-paths
# ---------------------------------------------------------------------------


def test_verify_paths_returns_only_existing_paths(tmp_path: Path) -> None:
    """Only paths that are real files on disk are echoed back."""
    real_file = tmp_path / "real.mkv"
    real_file.write_text("data")
    missing_path = str(tmp_path / "gone.mkv")

    response = TestClient(app).post(
        "/api/files/verify-paths", json={"paths": [str(real_file), missing_path]}
    )

    assert response.status_code == 200
    assert response.json() == {"existing": [str(real_file)]}


def test_verify_paths_decodes_encoded_path_before_checking(tmp_path: Path) -> None:
    """A percent-encoded candidate path pointing at a real file is reported as existing.

    Regression test (Bugbot finding on PR #568): candidate paths arrive in
    the JSON/DB-safe encoded transport form (see path_transport.py), not a
    directly usable filesystem path.
    """
    from jidou.services.path_transport import encode_path_bytes

    real_file = tmp_path / "100% Real.mkv"
    real_file.write_text("data")
    encoded_path = encode_path_bytes(str(real_file))
    assert "%25" in encoded_path  # sanity: the literal '%' really is escaped

    response = TestClient(app).post("/api/files/verify-paths", json={"paths": [encoded_path]})

    assert response.status_code == 200
    assert response.json() == {"existing": [encoded_path]}


def test_verify_paths_empty_list_returns_empty_list() -> None:
    """An empty candidate list returns an empty existing list, no filesystem work."""
    response = TestClient(app).post("/api/files/verify-paths", json={"paths": []})

    assert response.status_code == 200
    assert response.json() == {"existing": []}


def test_verify_paths_rejects_too_many_paths() -> None:
    """More than 500 candidate paths is rejected with a validation error."""
    response = TestClient(app).post(
        "/api/files/verify-paths", json={"paths": [f"/tmp/{i}.mkv" for i in range(501)]}
    )

    assert response.status_code == 422


def test_patch_file_unknown_episode_skips_validation_and_still_links() -> None:
    """PATCH episode_id for a row the lookup cannot find links without tracking checks."""
    from jidou.database import get_session

    f = _make_file(id=1, show_id=5)
    f.episode_id = None

    async def _missing_episode_session() -> AsyncMock:
        session = AsyncMock()
        file_result = MagicMock()
        file_result.scalar_one_or_none.return_value = f
        delete_result = MagicMock()
        ep_result = MagicMock()
        ep_result.scalar_one_or_none.return_value = None
        refreshed_result = MagicMock()
        refreshed_result.scalar_one.return_value = f
        session.execute = AsyncMock(
            side_effect=[file_result, delete_result, ep_result, refreshed_result]
        )
        session.flush = AsyncMock()
        yield session

    app.dependency_overrides[get_session] = _missing_episode_session
    try:
        response = TestClient(app).patch("/api/files/1", json={"episode_id": 777})
        assert response.status_code == 200
        assert f.episode_id == 777
    finally:
        app.dependency_overrides.clear()


def test_patch_file_status_and_error_message_applied_together() -> None:
    """PATCH applies status and an explicit error_message in the same request."""
    from jidou.database import get_session

    f = _make_file(id=1, status=FileStatus.ERROR)
    app.dependency_overrides[get_session] = _session_override(single=f)
    try:
        response = TestClient(app).patch(
            "/api/files/1", json={"status": "downloaded", "error_message": "fixed by hand"}
        )
        assert response.status_code == 200
        assert f.status == FileStatus.DOWNLOADED
        assert f.error_message == "fixed by hand"
    finally:
        app.dependency_overrides.clear()


def test_patch_file_unrecognised_integrity_error_is_reraised_after_rollback() -> None:
    """An IntegrityError with an unmapped pgcode is rolled back and propagates (500)."""
    from sqlalchemy.exc import IntegrityError

    from jidou.database import get_session

    f = _make_file(id=1, show_id=None)
    orig = Exception("check constraint violated")
    orig.pgcode = "23514"  # type: ignore[attr-defined]
    rollback = AsyncMock()

    async def _other_integrity_session() -> AsyncMock:
        session = AsyncMock()
        result = MagicMock()
        result.scalar_one_or_none.return_value = f
        # Without this, a missing re-raise would still 500 via the refresh
        # query's unset mock, so the test would not pin the re-raise.
        result.scalar_one.return_value = f
        session.execute = AsyncMock(return_value=result)
        session.flush = AsyncMock(side_effect=IntegrityError("stmt", {}, orig))
        session.rollback = rollback
        yield session

    app.dependency_overrides[get_session] = _other_integrity_session
    try:
        response = TestClient(app, raise_server_exceptions=False).patch(
            "/api/files/1", json={"show_id": 42}
        )
        assert response.status_code == 500
        rollback.assert_awaited_once()
    finally:
        app.dependency_overrides.clear()


def test_file_match_invalid_content_type_is_422_enum_error() -> None:
    """POST /api/files/{id}/match rejects an unknown content_type with an enum error."""
    from jidou.database import get_session

    f = _make_file(id=1, status=FileStatus.UNMATCHED)
    app.dependency_overrides[get_session] = _session_override(single=f)
    try:
        response = TestClient(app).post(
            "/api/files/1/match",
            json={"tmdb_id": 99, "local_path": "/x", "content_type": "documentary"},
        )
        assert response.status_code == 422
        error = response.json()["detail"][0]
        assert error["loc"][-1] == "content_type"
        assert error["type"] == "enum"
    finally:
        app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# GET /api/files?parsed_show_name=
# ---------------------------------------------------------------------------


def _capturing_session_override(
    executed: list[object],
) -> Callable[[], AsyncIterator[AsyncMock]]:
    """Session override that records every statement passed to ``execute``."""

    async def _mock_session() -> AsyncIterator[AsyncMock]:
        session = AsyncMock()
        result = MagicMock()
        result.scalars.return_value.all.return_value = []

        async def _execute(stmt: object, *args: object, **kwargs: object) -> MagicMock:
            executed.append(stmt)
            return result

        session.execute = AsyncMock(side_effect=_execute)
        session.scalar = AsyncMock(return_value=0)
        yield session

    return _mock_session


def _compiled(stmt: object) -> str:
    """Render a SQLAlchemy statement with literal values for assertions."""
    return str(stmt.compile(compile_kwargs={"literal_binds": True}))  # type: ignore[attr-defined]


def test_list_files_parsed_show_name_filter_is_case_insensitive_and_trimmed() -> None:
    """The parsed name is compared as lower(trim(column)) to sanitize_alias(value)."""
    from jidou.database import get_session

    executed: list[object] = []
    app.dependency_overrides[get_session] = _capturing_session_override(executed)
    try:
        response = TestClient(app).get("/api/files?parsed_show_name=%20Harbor%20Lights%20")
        assert response.status_code == 200
        sql = _compiled(executed[-1])
        assert "lower(trim(downloaded_files.parsed_show_name))" in sql
        assert "'harbor lights'" in sql
    finally:
        app.dependency_overrides.clear()


def test_list_files_parsed_show_name_combines_with_status() -> None:
    """The parsed-name predicate is ANDed with the status predicate."""
    from jidou.database import get_session

    executed: list[object] = []
    app.dependency_overrides[get_session] = _capturing_session_override(executed)
    try:
        response = TestClient(app).get("/api/files?status=unmatched&parsed_show_name=Harbor")
        assert response.status_code == 200
        sql = _compiled(executed[-1])
        assert "downloaded_files.status = 'unmatched'" in sql
        assert "lower(trim(downloaded_files.parsed_show_name)) = 'harbor'" in sql
    finally:
        app.dependency_overrides.clear()


def test_list_files_parsed_show_name_blank_is_422() -> None:
    """A provided but blank parsed_show_name is rejected, not treated as no filter."""
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(many=[])
    try:
        response = TestClient(app).get("/api/files?parsed_show_name=%20%20")
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()


def _folder_session_override(
    executed: list[object], rows: list[tuple[int, str]], total: int = 2
) -> Callable[[], AsyncIterator[AsyncMock]]:
    """Session whose ``execute`` returns (id, remote_path) rows, as the folder filter reads."""

    async def _mock_session() -> AsyncIterator[AsyncMock]:
        session = AsyncMock()
        result = MagicMock()
        result.all.return_value = rows
        result.scalars.return_value.all.return_value = []

        async def _execute(stmt: object, *args: object, **kwargs: object) -> MagicMock:
            executed.append(stmt)
            return result

        session.execute = AsyncMock(side_effect=_execute)
        session.scalar = AsyncMock(return_value=total)
        yield session

    return _mock_session


def test_list_files_no_parsed_name_keeps_only_null_or_blank_names() -> None:
    from jidou.database import get_session

    executed: list[object] = []
    app.dependency_overrides[get_session] = _capturing_session_override(executed)
    try:
        response = TestClient(app).get("/api/files?status=unmatched&no_parsed_name=true")
        assert response.status_code == 200
        sql = _compiled(executed[-1])
        assert "trim(coalesce(downloaded_files.parsed_show_name, ''))" in sql
        assert "downloaded_files.status = 'unmatched'" in sql
    finally:
        app.dependency_overrides.clear()


def test_list_files_folder_path_limits_to_the_files_the_folder_rule_selects() -> None:
    from unittest.mock import patch

    from jidou.database import get_session

    executed: list[object] = []
    rows = [(1, "/r/Show/Season 1/a.mkv"), (3, "/r/Show/Extras/c.mkv"), (4, "/r/Other/d.mkv")]
    app.dependency_overrides[get_session] = _folder_session_override(executed, rows)
    try:
        with patch("jidou.api.routes.files.settings") as mock_settings:
            mock_settings.folder_scan_roots = ["/r"]
            response = TestClient(app).get("/api/files?folder_path=/r/Show&limit=1&offset=1")
        assert response.status_code == 200
        prefix_sql = _compiled(executed[0])
        assert "downloaded_files.remote_path LIKE '/r/Show/%'" in prefix_sql
        final_sql = _compiled(executed[-1])
        assert "downloaded_files.id IN (1)" in final_sql
    finally:
        app.dependency_overrides.clear()


def test_list_files_folder_path_escapes_like_wildcards() -> None:
    from unittest.mock import patch

    from jidou.database import get_session

    executed: list[object] = []
    app.dependency_overrides[get_session] = _folder_session_override(executed, [], total=0)
    try:
        with patch("jidou.api.routes.files.settings") as mock_settings:
            mock_settings.folder_scan_roots = ["/r"]
            response = TestClient(app).get("/api/files?folder_path=/r/100%25_done")
        assert response.status_code == 200
        assert response.headers["X-Total-Count"] == "0"
        assert response.json() == []
        assert r"LIKE '/r/100\%\_done/%'" in _compiled(executed[0])
    finally:
        app.dependency_overrides.clear()


def test_list_files_folder_path_blank_is_422() -> None:
    from jidou.database import get_session

    app.dependency_overrides[get_session] = _session_override(many=[])
    try:
        response = TestClient(app).get("/api/files?folder_path=%20%20")
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_match_file_passes_remember_folder_and_the_scan_roots_to_the_orchestrator() -> None:
    from unittest.mock import patch

    from jidou.database import get_session

    f = _make_file(id=1, status=FileStatus.UNMATCHED)

    async def _session() -> AsyncMock:
        session = AsyncMock()
        file_result = MagicMock()
        file_result.scalar_one_or_none.return_value = f
        reload_result = MagicMock()
        reload_result.scalar_one.return_value = f
        session.execute = AsyncMock(side_effect=[file_result, reload_result])
        yield session

    app.dependency_overrides[get_session] = _session
    try:
        with (
            patch("jidou.api.routes.files.ManualMatchOrchestrator") as orch_cls,
            patch("jidou.api.routes.files.settings") as mock_settings,
        ):
            mock_settings.folder_scan_roots = ["/in"]
            orch_cls.return_value.match = AsyncMock(return_value=f)
            response = TestClient(app).post(
                "/api/files/1/match", json={"show_id": 5, "remember_folder": True}
            )
        assert response.status_code == 200
        assert orch_cls.call_args.kwargs["remote_roots"] == ["/in"]
        assert orch_cls.return_value.match.await_args.args[1].remember_folder is True
    finally:
        app.dependency_overrides.clear()


def test_list_files_folder_path_outside_the_scan_roots_is_422() -> None:
    """A path not strictly below a scan root cannot be a folder, so it never scans the table."""
    from unittest.mock import patch

    from jidou.database import get_session

    executed: list[object] = []
    app.dependency_overrides[get_session] = _folder_session_override(executed, [])
    try:
        with patch("jidou.api.routes.files.settings") as mock_settings:
            mock_settings.folder_scan_roots = ["/r"]
            client = TestClient(app)
            for path in ("/", "/r", "/x/Show"):
                assert client.get("/api/files", params={"folder_path": path}).status_code == 422
        assert executed == []
    finally:
        app.dependency_overrides.clear()
